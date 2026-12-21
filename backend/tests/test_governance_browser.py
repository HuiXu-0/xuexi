"""手动浏览器回归：在 backend 目录设置 RUN_BROWSER=1 后单独运行此文件。"""

import os
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest
import uvicorn

from app.main import app
from app.models import LearningPlan, LearningTask, ModerationCase, ModerationReview, PlanStage, Resource


@pytest.mark.skipif(os.getenv("RUN_BROWSER") != "1", reason="需要 Chrome、Vite 和 playwright-core")
def test_governance_browser(db, seeded):
    db.add(Resource(id="e2e-note", title="实验记录", resource_type="platform_note",
                    author_id="u_teacher", status="published"))
    db.add(Resource(id="e2e-returned", title="作品说明", resource_type="platform_note",
                    author_id="u_student", status="returned"))
    db.add(ModerationCase(id="e2e-case", content_type="platform_note", content_id="e2e-returned",
                          status="returned_to_author", submitter_id="u_student"))
    db.flush()
    db.add(ModerationReview(id="e2e-review", case_id="e2e-case", action="return", reason="请补充作品授权"))
    plan = LearningPlan(id="e2e-plan", user_id="u_student", status="active")
    plan.stages = [PlanStage(id="e2e-stage", title="电路练习", sequence=1, tasks=[
        LearningTask(id="e2e-task", title="记录实验电压")
    ])]
    db.add(plan)
    db.commit()

    run_browser("verify-governance.mjs", seeded)


def run_browser(script, seeded, *args):
    """在临时回环端口上运行已使用测试库夹具的浏览器场景。"""
    root = Path(__file__).resolve().parents[2]
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            assert server.started
            subprocess.run(
                ["node", f"scripts/{script}", str(port), *args], cwd=root,
                env={**os.environ, "TEST_LOGIN_PASSWORD": seeded["password"]},
                check=True, timeout=180,
            )
        finally:
            server.should_exit = True
            thread.join(timeout=5)
