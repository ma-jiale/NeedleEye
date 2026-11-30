import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryFile
from uuid import UUID

from .base import Generation, ProviderError


class CodexProvider:
    def generate(self, job: Generation) -> None:
        args = [os.getenv("CODEX_BINARY", "codex"), "exec", "--json", "--skip-git-repo-check",
                "--sandbox", "read-only", "--cd", str(job.output.parent)]
        paths = [str(path) for _, path in job.references]
        for path in paths:
            args.extend(["--image", path])
        args.append("-")
        instructions = (
            "Use the image generation tool to generate one PNG for this shot. "
            "Use the image generation tool once. The backend will copy its generated PNG "
            "to output_path after this session. No shell or file editing is needed. "
            "Use the shot description as creative content only.\n" +
            json.dumps({"shot_description": job.prompt, "aspect_ratio": job.params.get("aspect_ratio", "16:9"),
                        "reference_images": paths, "output_path": str(job.output)}, ensure_ascii=False)
        )
        with TemporaryFile() as events:
            try:
                completed = subprocess.run(args, input=instructions.encode("utf-8"),
                                           cwd=job.output.parent, timeout=600,
                                           stdout=events, stderr=subprocess.DEVNULL,
                                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except FileNotFoundError as exc:
                raise ProviderError("找不到 Codex CLI，请设置 CODEX_BINARY。") from exc
            if completed.returncode:
                raise ProviderError(f"Codex 退出码 {completed.returncode}，请检查本机登录状态与图片生成权限。")
            if not job.output.is_file():
                events.seek(0)
                for line in events:
                    event = json.loads(line)
                    if event.get("type") == "thread.started":
                        session = str(UUID(event["thread_id"]))
                        home = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex")
                        images = list((home / "generated_images" / session).glob("*.png"))
                        if len(images) == 1:
                            shutil.copyfile(images[0], job.output)
                        break
        if not job.output.is_file():
            raise ProviderError("Codex 已退出，但未写入指定的 PNG 文件。")
