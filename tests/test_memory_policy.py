import asyncio
import json
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, AsyncMock

from vstudio.config import settings
from vstudio.memory_policy import GPUReading, MemoryPolicy, ModelLayout, inspect_weights, read_gpu
from vstudio.resident_runtime import ResidentRuntime
from vstudio.task_queue import VideoTask


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for key, value in dict(data_root=self.tmp.name, gpu_memory_mode='auto',
                               gpu_reserve_gib=16, gpu_working_gib=32,
                               gpu_margin_gib=4, host_reserve_gib=32,
                               dit_resident_layers=4, pin_cpu_memory=False).items():
            p = patch.object(settings, key, value)
            p.start()
            self.addCleanup(p.stop)
        self.policy = MemoryPolicy()
        self.policy.layout = ModelLayout('checkpoint1', [1232] * 50, 134 * 1024**3)
        self.task = VideoTask(prompt='test')

    def readings(self, free=90*1024, own=0):
        return [GPUReading('GPU-test', 140*1024, 140*1024-free, free, own)] * 2

    def test_maximizes_layers_without_spending_shared_reserve(self):
        plan = self.policy.select(self.readings(), self.task)
        self.assertGreater(plan.resident_layers, 4)
        self.assertLessEqual(plan.expected_peak_mib + plan.reserve_mib, 90*1024)
        self.assertGreater(plan.expected_peak_mib + 1232, plan.budget_mib)

    def test_lowest_sample_and_own_allocations_count_but_foreign_allocations_do_not(self):
        readings = self.readings(free=60*1024, own=20*1024)
        readings.append(GPUReading('GPU-test', 140*1024, 100*1024, 40*1024, 20*1024))
        plan = self.policy.select(readings, self.task)
        self.assertEqual(plan.budget_mib, (40+20-16)*1024)
        self.assertLessEqual(plan.expected_peak_mib, plan.budget_mib)

    def test_unknown_larger_workload_does_not_reuse_small_workload_estimate(self):
        small = self.policy.select(self.readings(free=130*1024), self.task)
        big = self.policy.select(self.readings(free=130*1024), VideoTask(prompt='test', duration_seconds=10))
        self.assertLess(big.resident_layers, small.resident_layers)
        self.assertGreater(big.working_mib, small.working_mib)

    def test_insufficient_gpu_or_missing_telemetry_refuses_to_start(self):
        with self.assertRaisesRegex(RuntimeError, '显存不足'):
            self.policy.select(self.readings(free=10*1024), self.task)
        with self.assertRaises(RuntimeError):
            self.policy.select([], self.task)

    def test_fixed_mode_still_checks_budget(self):
        with patch.object(settings, 'gpu_memory_mode', 'fixed'):
            self.assertEqual(self.policy.select(self.readings(), self.task).resident_layers, 4)
            with self.assertRaisesRegex(RuntimeError, '显存不足'):
                self.policy.select(self.readings(free=20*1024), self.task)

    def test_observed_stage_peaks_are_reused_only_for_matching_checkpoint_and_workload(self):
        plan = self.policy.select(self.readings(), self.task)
        self.policy.record(self.task, plan, plan.layer_weights_mib + 18*1024, 12*1024)
        learned = self.policy.select(self.readings(), self.task)
        self.assertTrue(learned.measured)
        self.assertEqual(learned.working_mib, 18*1024)
        self.assertGreater(learned.resident_layers, plan.resident_layers)
        self.assertFalse(self.policy.select(self.readings(), VideoTask(prompt='different', first_frame_id='f'*32)).measured)
        self.policy.layout.fingerprint = 'new-weights'
        self.assertFalse(self.policy.select(self.readings(), self.task).measured)

    def test_missing_samples_and_corrupt_history_do_not_create_false_measurements(self):
        self.policy.profile_file.write_text('incomplete json')
        plan = self.policy.select(self.readings(), self.task)
        self.assertFalse(plan.measured)
        self.policy.record(self.task, plan, 0, 100)
        self.assertEqual(self.policy.profiles(), {})

    def test_separate_stage_budgets_fit_43_layers_without_spending_reserve(self):
        readings = self.readings(free=93265)
        initial = self.policy.select(readings, self.task)
        self.assertEqual(initial.resident_layers, 32)
        self.policy.record(self.task, initial, 58414, 46112)
        with patch.object(settings, 'gpu_memory_mode', 'fixed'), \
             patch.object(settings, 'dit_resident_layers', 43):
            plan = self.policy.select(readings, self.task)
        self.assertEqual(plan.resident_layers, 43)
        self.assertEqual(plan.working_mib, 58414 - 32*1232)
        self.assertEqual(plan.other_peak_mib, 46112)
        self.assertLessEqual(plan.expected_peak_mib + plan.reserve_mib, 93265)
        self.assertGreater(plan.peak_for(44*1232), plan.budget_mib)

    def test_legacy_measurement_does_not_add_other_stage_peak_to_dit_weights(self):
        readings = self.readings(free=93265)
        initial = self.policy.select(readings, self.task)
        self.policy.profile_file.write_text(json.dumps({'version':1,'profiles':{
            initial.profile_key: {'working_mib':46112,'peak_mib':58414,'resident_layers':32,'samples':1}}}))
        with patch.object(settings, 'gpu_memory_mode', 'fixed'), \
             patch.object(settings, 'dit_resident_layers', 43):
            plan = self.policy.select(readings, self.task)
        self.assertTrue(plan.measured)
        self.assertEqual(plan.resident_layers,43)
        self.assertEqual(plan.other_peak_mib,46112)

    def test_large_non_dit_stage_cannot_be_hidden_by_adding_fewer_dit_layers(self):
        readings = self.readings(free=93265)
        initial = self.policy.select(readings, self.task)
        self.policy.record(self.task, initial, 58414, 100*1024)
        with self.assertRaisesRegex(RuntimeError,'显存不足'):
            self.policy.select(readings,self.task)

    def test_fixed_43_rejects_smaller_capacity_instead_of_silently_reducing_layers(self):
        readings = self.readings(free=93265)
        initial = self.policy.select(readings,self.task)
        self.policy.record(self.task,initial,58414,46112)
        with patch.object(settings,'gpu_memory_mode','fixed'), \
             patch.object(settings,'dit_resident_layers',43):
            with self.assertRaisesRegex(RuntimeError,'显存不足'):
                self.policy.select(self.readings(free=85*1024),self.task)

    def test_host_preflight_includes_weights_and_loader_staging(self):
        with patch('vstudio.memory_policy.host_available_bytes', return_value=180*1024**3):
            with self.assertRaisesRegex(RuntimeError, '主机内存不足'):
                self.policy.check_host(loading=True)
            self.policy.check_host(loading=False)

    def test_foreign_gpu_processes_are_excluded(self):
        outputs = ['GPU-test, 140000, 70000, 69000, 2\n', '10, 1000\n11, 2000\n12, 3000\n']
        with patch('vstudio.memory_policy.subprocess.check_output', side_effect=outputs), \
             patch('vstudio.memory_policy.os.getpgid', side_effect=[42, 99, ProcessLookupError()]):
            reading = read_gpu(42)
            self.assertEqual(reading.own_mib, 1000)
            self.assertEqual(reading.device_index, 2)

    def test_headers_include_nested_vae_and_exclude_token_refiner_from_main_layers(self):
        root = Path(self.tmp.name) / 'FL2VA'
        for component in ['transformer', 'text_encoder', 'video_vae/source', 'audio_vae']:
            directory = root / component
            directory.mkdir(parents=True)
            names = ['blocks.0.weight', 'blocks.1.weight', 'token_refiner.blocks.0.weight'] if component == 'transformer' else ['weight']
            header = json.dumps({name: dict(dtype='F32', shape=[1], data_offsets=[4*i, 4*(i+1)])
                                 for i, name in enumerate(names)}).encode()
            (directory/'model.safetensors').write_bytes(struct.pack('<Q', len(header)) + header + b'\0'*(len(names)*4))
        layout = inspect_weights(Path(self.tmp.name))
        self.assertEqual(layout.layers_mib, [4/1024**2]*2)
        self.assertEqual(layout.total_weight_bytes, 24)


class ReuseTests(unittest.IsolatedAsyncioTestCase):
    async def test_idle_model_reuses_weights_when_more_memory_becomes_free(self):
        runtime = ResidentRuntime()
        runtime.process = SimpleNamespace(pid=10, returncode=None)
        runtime.policy.layout = ModelLayout('model', [1024]*50, 1)
        runtime.memory_plan = SimpleNamespace(resident_layers=10)
        candidate = SimpleNamespace(resident_layers=30, working_mib=10000, margin_mib=4000,
                                    peak_for=lambda weights: 10000+4000+weights)
        with patch.object(runtime.policy, 'prepare', return_value=candidate), \
             patch.object(runtime.policy, 'check_host'), \
             patch.object(runtime, '_close', new_callable=AsyncMock) as close:
            await runtime._prepare_reuse(VideoTask(prompt='test'))
            close.assert_not_awaited()
        self.assertEqual(runtime.memory_plan.resident_layers, 10)
        self.assertEqual(runtime.memory_plan.expected_peak_mib, 24240)

    async def test_smaller_budget_closes_only_owned_runtime_at_request_boundary(self):
        runtime = ResidentRuntime()
        runtime.process = SimpleNamespace(pid=10, returncode=None)
        runtime.memory_plan = SimpleNamespace(resident_layers=30)
        with patch.object(runtime.policy, 'prepare', return_value=SimpleNamespace(resident_layers=8)), \
             patch.object(runtime.policy, 'check_host'), \
             patch.object(runtime, '_close', new_callable=AsyncMock) as close:
            await runtime._prepare_reuse(VideoTask(prompt='test'))
            close.assert_awaited_once()

    async def test_sampling_failure_is_unknown_not_fabricated_zero(self):
        runtime = ResidentRuntime()
        runtime.process = SimpleNamespace(pid=10, returncode=None)
        runtime.gpu_memory = dict(available=True, model_mib=20000)
        with patch('vstudio.resident_runtime.read_gpu', side_effect=OSError('driver unavailable')):
            await runtime._sample_gpu()
        self.assertFalse(runtime.gpu_memory['available'])
        self.assertNotIn('model_mib', runtime.gpu_memory)

    async def test_stage_peaks_are_separate_and_observations_survive_in_task_directory(self):
        runtime = ResidentRuntime()
        runtime.process = SimpleNamespace(pid=10, returncode=None)
        runtime._planning_task = VideoTask(prompt='test')
        runtime._collecting = True
        with tempfile.TemporaryDirectory() as root:
            runtime._planning_task.log_file_path = str(Path(root) / 'generate.log')
            runtime._stage = 'MiniMaxH3DenoisingStage'
            with patch('vstudio.resident_runtime.read_gpu', return_value=GPUReading('GPU-test',140000,80000,59000,30000)):
                await runtime._sample_gpu()
            runtime._stage = 'MiniMaxH3DecodingStage'
            with patch('vstudio.resident_runtime.read_gpu', return_value=GPUReading('GPU-test',140000,60000,79000,10000)):
                await runtime._sample_gpu()
            self.assertEqual((runtime._denoise_peak, runtime._other_peak), (30000,10000))
            self.assertEqual(runtime._planning_task.gpu_peak_mib,30000)
            self.assertEqual(runtime._planning_task.gpu_min_free_mib,59000)
            self.assertEqual(json.loads((Path(root)/'gpu-memory.json').read_text())['peak_mib'],30000)

    async def test_chosen_budget_reaches_engine_flags_and_device_selection(self):
        runtime = ResidentRuntime()
        runtime.memory_plan = SimpleNamespace(resident_layers=32, gpu_uuid='GPU-chosen', gpu_index=2)
        with patch.object(settings,'pin_cpu_memory',False):
            command = runtime.command()
            self.assertEqual(command[command.index('--dit-layerwise-resident-layers')+1],'32')
            self.assertEqual(command[command.index('--pin-cpu-memory')+1],'false')
            self.assertEqual(runtime.environment()['CUDA_VISIBLE_DEVICES'],'2')

    async def test_manual_model_output_is_kept_without_a_generation_task(self):
        runtime = ResidentRuntime()
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)/'load.log'
            runtime._model_log = path.open('ab',buffering=0)
            stream = asyncio.StreamReader()
            stream.feed_data(b'Traceback: device initialization failed\n')
            stream.feed_eof()
            await runtime._copy_logs(stream)
            await runtime._close()
            self.assertIn('device initialization failed',path.read_text())
