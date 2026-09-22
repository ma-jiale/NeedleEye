import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from PIL import Image
from pydantic import ValidationError
from vstudio.config import settings
from vstudio.media import h3_request, image_path, save_image
from vstudio.task_queue import TaskCreateReq, TaskQueue, VideoTask


def picture(fmt='PNG', size=(96, 64)):
    buf = io.BytesIO()
    Image.new('RGB', size, (190, 80, 20)).save(buf, format=fmt)
    return buf.getvalue()


class MediaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.config = patch.object(settings, 'data_root', self.tmp.name)
        self.config.start()

    def tearDown(self):
        self.config.stop()
        self.tmp.cleanup()

    def test_three_modes_and_history_roundtrip(self):
        first = save_image('alice', picture())['image_id']
        last = save_image('alice', picture('JPEG'))['image_id']
        queue = TaskQueue(Path(self.tmp.name)/'tasks.json')
        for ids, indices in [((None,None),[]), ((first,None),[0]), ((first,last),[0,-1])]:
            task = VideoTask(owner_id='alice',prompt='A cat turns around',first_frame_id=ids[0],last_frame_id=ids[1])
            payload = h3_request(task)
            self.assertEqual(payload['task'], 'fl2va' if indices else 't2va')
            self.assertEqual([c['frame_index'] for c in payload['conditions']],indices)
            self.assertTrue(all(Path(c['uri']).is_file() for c in payload['conditions']))
            queue.add(task)
        loaded = TaskQueue(queue.storage_file).get(task.task_id)
        self.assertEqual((loaded.first_frame_id, loaded.last_frame_id),(first,last))

    def test_reject_tail_only_paths_and_invalid_images(self):
        with self.assertRaises(ValidationError):
            TaskCreateReq(prompt='test',last_frame_id='a'*32)
        with self.assertRaises(ValidationError):
            TaskCreateReq(prompt='test',first_frame_id='../../etc/passwd')
        for blob in [b'not an image', picture('GIF'), picture(size=(16,16)), b'x'*(15*1024*1024+1)]:
            with self.assertRaises(ValueError): save_image('alice',blob)

    def test_images_cannot_cross_users(self):
        image = save_image('alice',picture())['image_id']
        with self.assertRaises(ValueError):
            h3_request(VideoTask(owner_id='bob',prompt='test',first_frame_id=image))

    def test_exif_orientation_and_transparency(self):
        buf=io.BytesIO(); img=Image.new('RGB',(100,60)); exif=img.getexif(); exif[274]=6
        img.save(buf,format='JPEG',exif=exif)
        result=save_image('alice',buf.getvalue())
        self.assertEqual((result['width'],result['height']),(60,100))
        buf=io.BytesIO();Image.new('RGBA',(64,64),(0,0,0,0)).save(buf,format='PNG')
        result=save_image('alice',buf.getvalue())
        with Image.open(image_path('alice',result['image_id'])) as image:
            self.assertEqual(image.getpixel((0,0)),(255,255,255))


class KeyframeAPITests(unittest.IsolatedAsyncioTestCase):
    async def test_authenticated_upload_create_read_and_isolation(self):
        from vstudio import server
        from vstudio.auth import User
        with tempfile.TemporaryDirectory() as root, patch.object(settings,'data_root',root), \
             patch.object(server,'task_queue',TaskQueue(Path(root)/'tasks.json')), \
             patch.object(server.engine_manager,'start_engine',new_callable=AsyncMock) as start:
            alice=User(id='alice',username='alice',is_admin=False,is_active=True,created_at=0)
            bob=alice.model_copy(update={'id':'bob','username':'bob'})
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app),base_url='http://test') as client:
                self.assertEqual((await client.post('/api/images',content=picture())).status_code,401)
                server.app.dependency_overrides[server.get_current_user]=lambda:alice
                try:
                    uploaded=await client.post('/api/images',content=picture(),headers={'Content-Type':'image/png'})
                    self.assertEqual(uploaded.status_code,200,uploaded.text)
                    image=uploaded.json()['image_id']
                    response=await client.get('/api/images/'+image)
                    self.assertEqual(response.status_code,200)
                    self.assertIn('private',response.headers['cache-control'])
                    for fields in [{}, {'first_frame_id':image}, {'first_frame_id':image,'last_frame_id':image}]:
                        response=await client.post('/api/tasks',json={'prompt':'A bird moves',**fields})
                        self.assertEqual(response.status_code,200,response.text)
                        self.assertEqual(response.json()['first_frame_id'],fields.get('first_frame_id'))
                    self.assertEqual(start.await_count,3)
                    self.assertEqual((await client.post('/api/tasks',json={'prompt':'test','last_frame_id':image})).status_code,422)
                    server.app.dependency_overrides[server.get_current_user]=lambda:bob
                    self.assertEqual((await client.get('/api/images/'+image)).status_code,404)
                    self.assertEqual((await client.post('/api/tasks',json={'prompt':'test','first_frame_id':image})).status_code,404)
                    self.assertEqual(start.await_count,3)
                    self.assertEqual((await client.post('/api/images',content=b'fake')).status_code,400)
                    self.assertEqual((await client.post('/api/images',content=b'x'*(15*1024*1024+1))).status_code,413)
                finally:
                    server.app.dependency_overrides.clear()

class RuntimeInputTests(unittest.IsolatedAsyncioTestCase):
    async def test_resident_http_payload_contains_both_keyframes(self):
        from vstudio.resident_runtime import ResidentRuntime
        class Runtime(ResidentRuntime):
            @property
            def alive(self): return True
            async def _ensure_ready(self, client): pass
            async def _close(self): pass
        seen=[]
        def handle(request):
            if request.method=='POST':
                import json
                seen.append(json.loads(request.content))
                return httpx.Response(200,json={'id':'sample'})
            if request.url.path.endswith('/content'):
                return httpx.Response(200,content=b'video'*2000)
            return httpx.Response(200,json={'status':'completed'})
        client=httpx.AsyncClient
        with tempfile.TemporaryDirectory() as root, patch.object(settings,'data_root',root), \
             patch('vstudio.resident_runtime.httpx.AsyncClient',lambda **kw:client(**kw,transport=httpx.MockTransport(handle))):
            first=save_image('alice',picture())['image_id']; last=save_image('alice',picture())['image_id']
            task=VideoTask(owner_id='alice',prompt='test',first_frame_id=first,last_frame_id=last)
            await Runtime().generate(task,Path(root)/'out.mp4',Path(root)/'log',lambda:None)
            self.assertEqual(seen[0]['task'],'fl2va')
            self.assertEqual([c['frame_index'] for c in seen[0]['conditions']],[0,-1])
            self.assertTrue(all(Path(c['uri']).is_file() for c in seen[0]['conditions']))

    async def test_legacy_config_preserves_keyframes(self):
        import json
        from vstudio.engine_manager import EngineManager
        with tempfile.TemporaryDirectory() as root, patch.object(settings,'data_root',root), \
             patch.object(settings,'outputs_dir',str(Path(root)/'outputs')), patch.object(settings,'mock_mode',True):
            first=save_image('alice',picture())['image_id']
            queue=TaskQueue(Path(root)/'tasks.json')
            task=queue.add(VideoTask(owner_id='alice',prompt='test',first_frame_id=first,num_inference_steps=1))
            await EngineManager(queue)._execute_job_task(task)
            config=json.loads((Path(root)/'stage1'/f'run-{task.task_id}'/'config.json').read_text())
            self.assertEqual(config['task'],'fl2va')
            self.assertEqual(config['conditions'][0]['frame_index'],0)
