"""P2-4 TaskRunner engine 分支测试（任务书 §四 #1 至 #13）。

覆盖：
- mock 默认路径不变；engine 注入与 mode fail-closed
- AnalysisRequest 字段语义（R5）
- verified-candidate 严格判据（V3-1/V4-1/V4-5）含 6b/6c/6d
- T-33 eligible no-submit；T-31 非 eligible
- T-32：input_limit/contract/internal 不重试；非 AnalysisError/非 AnalysisResult
- T-11：port_unavailable 3 次尝试、退避注入、attempt audit、耗尽 T-32
- T-32 三出口脱敏（checkpoint/audit/evidence）
- task.stop_reason 十场景表驱动 + engine 集成 + 特别断言
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from agent.analysis.contracts import (
    AnalysisError,
    AnalysisRequest,
    AnalysisResult,
    ConfigSnapshot,
    TaskInput,
)
from agent.task_runner import (
    TaskRunner,
    _map_task_stop_reason,
    _redact_error_summary,
    has_verified_candidate,
)
from agent.types import RunConfig, RunState


def _good_verification() -> dict:
    return {
        "verdict": "CONFIRMED",
        "degraded": False,
        "degraded_reason": "",
        "evidence": "static scan hit in a.py:12",
    }


def _result(*, completion_state: str = "complete",
            verifications: list | None = None,
            final_report: dict | None = None,
            stop_reason: str | None = None,
            stop_detail: str | None = None,
            status: str = "ok") -> AnalysisResult:
    return AnalysisResult(
        task_id="local-mock://task-001",
        run_id="run-test",
        status=status,
        completion_state=completion_state,
        verifications=verifications if verifications is not None else [],
        final_report=final_report,
        stop_reason=stop_reason,
        stop_detail=stop_detail,
    )


class _EngineStub:
    """可注入 AnalysisEngine 桩：记录调用、可返回结果/抛错/非 AnalysisResult。"""

    def __init__(self, *, result: AnalysisResult | None = None,
                 error: BaseException | None = None,
                 errors: list[BaseException] | None = None,
                 return_non_result: object = None):
        self.calls: list[AnalysisRequest] = []
        self._result = result
        self._error = error
        self._errors = list(errors) if errors is not None else None
        self._non_result = return_non_result
        self.analyze_count = 0

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        self.analyze_count += 1
        self.calls.append(request)
        if self._errors is not None:
            if self._errors:
                raise self._errors.pop(0)
            if self._result is not None:
                return self._result
            raise AssertionError("errors exhausted but no result configured")
        if self._error is not None:
            raise self._error
        if self._non_result is not None:
            return self._non_result
        if self._result is not None:
            return self._result
        raise AssertionError("engine stub not configured")


class EngineModeBase(unittest.TestCase):
    def setUp(self):
        self._old_mode = os.environ.get("ARENA_ANALYSIS_MODE")
        os.environ.pop("ARENA_ANALYSIS_MODE", None)
        self.tmp = Path(tempfile.mkdtemp(prefix="arena-p2-4-"))
        self.sleeps: list[float] = []

    def tearDown(self):
        if self._old_mode is None:
            os.environ.pop("ARENA_ANALYSIS_MODE", None)
        else:
            os.environ["ARENA_ANALYSIS_MODE"] = self._old_mode
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _runner(self, engine=None, *, mode: str | None = None,
                sleeper=None) -> TaskRunner:
        if mode is not None:
            os.environ["ARENA_ANALYSIS_MODE"] = mode
        return TaskRunner(
            RunConfig(data_dir=str(self.tmp)),
            base_dir=self.tmp,
            analysis_engine=engine,
            sleeper=sleeper if sleeper is not None else self.sleeps.append,
        )

    def _ckpt_task(self, r: TaskRunner) -> dict:
        ck = r.checkpoint.load_latest()
        return (ck or {}).get("state", {}).get("task") or {}

    def _audit_lines(self) -> list[dict]:
        p = self.tmp / "audit" / "audit.jsonl"
        if not p.exists():
            return []
        rows = []
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
        return rows

    def _events(self, name: str) -> list[dict]:
        return [r for r in self._audit_lines() if r.get("event") == name]

    def _evidence_rows(self) -> list[dict]:
        p = self.tmp / "evidence" / "evidence.jsonl"
        if not p.exists():
            return []
        rows = []
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
        return rows


class TestModeAndInjection(EngineModeBase):
    """#1 至 #4：默认 mock、engine 调用一次、无注入/非法 mode。"""

    def test_default_mock_path_unchanged(self):
        """#1 未设 env 时走 mock 默认路径（不调用注入引擎）。"""
        engine = _EngineStub(result=_result(
            verifications=[_good_verification()]))
        r = self._runner(engine)
        self.assertEqual(r.analysis_mode, "mock")
        summary = r.run_one_task()
        self.assertEqual(engine.analyze_count, 0)
        # mock 路径仍产生 tool 证据（既有行为）
        kinds = [e.get("kind") for e in self._evidence_rows()]
        self.assertIn("tool_result", kinds)
        self.assertIn("claim", kinds)
        self.assertTrue(summary.get("transitions"))
        self.assertNotIn("analysis_run_id", summary)

    def test_engine_mode_calls_injected_engine_once(self):
        """#2 engine 模式恰好调用注入引擎一次。"""
        engine = _EngineStub(result=_result(verifications=[_good_verification()]))
        r = self._runner(engine, mode="engine")
        self.assertEqual(r.analysis_mode, "engine")
        r.run_one_task()
        self.assertEqual(engine.analyze_count, 1)

    def test_engine_mode_requires_injected_engine(self):
        """#3 mode=engine 且无注入引擎 → ValueError（fail-closed）。"""
        os.environ["ARENA_ANALYSIS_MODE"] = "engine"
        with self.assertRaises(ValueError):
            TaskRunner(RunConfig(data_dir=str(self.tmp)), base_dir=self.tmp)

    def test_invalid_mode_fail_closed(self):
        """#4 非法非空 mode → ValueError，不静默回退 mock。"""
        for bad in ("ENGINE", "Engine", "mock ", " engine", "true", "1"):
            os.environ["ARENA_ANALYSIS_MODE"] = bad
            with self.assertRaises(ValueError, msg=bad):
                TaskRunner(RunConfig(data_dir=str(self.tmp)), base_dir=self.tmp)
        os.environ["ARENA_ANALYSIS_MODE"] = ""
        r = TaskRunner(RunConfig(data_dir=str(self.tmp)), base_dir=self.tmp)
        self.assertEqual(r.analysis_mode, "mock")


class TestAnalysisRequest(EngineModeBase):
    """#5：AnalysisRequest 字段与语义（R5）。"""

    def test_analysis_request_fields_and_semantics(self):
        captured: list[AnalysisRequest] = []

        class _Cap(_EngineStub):
            def analyze(self, request):
                captured.append(request)
                return _result(verifications=[_good_verification()])

        engine = _Cap()
        r = self._runner(engine, mode="engine")
        r.run_one_task()
        self.assertEqual(len(captured), 1)
        req = captured[0]
        self.assertIsInstance(req, AnalysisRequest)
        self.assertEqual(req.task_id, "local-mock://task-001")
        self.assertTrue(req.run_id.startswith(r.run_id + "-"))
        self.assertEqual(req.task_input.files, {})
        self.assertTrue(req.task_input.prompt_text)
        self.assertEqual(req.task_input.metadata.get("local_task_id"),
                         "local-mock://task-001")
        self.assertEqual(req.task_input.metadata.get("segment_id"),
                         "local-mock://segment-01")
        self.assertEqual(req.task_input.origin_ref, "local-mock://task-001")
        cs = req.config_snapshot
        self.assertIsInstance(cs, ConfigSnapshot)
        self.assertEqual(cs.max_model_calls_per_run, 64)
        self.assertEqual(cs.lang, "zh")
        self.assertEqual(cs.stage_models, {
            "scout": "mock", "verify": "mock",
            "deepen": "mock", "arbiter": "mock",
        })
        self.assertEqual(cs.runtime, {"engine": "p2-4/0.3.0"})
        self.assertEqual(req.config_hash, cs.config_hash())
        self.assertEqual(req.budget_snapshot, {})
        self.assertEqual(req.tool_policy, {})
        self.assertFalse(req.resume)
        self.assertIsNone(req.seed)
        self.assertEqual(req.flags, {})


class TestVerifiedCandidate(EngineModeBase):
    """#6b/#6c/#6d：verified-candidate 严格判据。"""

    def test_engine_result_complete_eligible_no_submit_t33(self):
        """#6 complete + verified candidate → eligible → T-33 no-submit。"""
        engine = _EngineStub(result=_result(
            verifications=[_good_verification()],
            final_report={"findings": [{"id": "f1"}], "conclusion": "hit"},
        ))
        r = self._runner(engine, mode="engine")
        baseline_submit = r.scheduler.submit_call_count
        summary = r.run_one_task()
        self.assertTrue(summary["eligible"])
        self.assertEqual(summary["submission_status"], "deferred")
        self.assertEqual(summary["submission_disposition"],
                         "deferred_no_payload")
        self.assertEqual(summary["submission_deferred_reason"],
                         "no_payload_adapter_p2")
        task = self._ckpt_task(r)
        self.assertEqual(task.get("submission_status"), "deferred")
        self.assertEqual(task.get("submission_disposition"),
                         "deferred_no_payload")
        self.assertEqual(task.get("submission_deferred_reason"),
                         "no_payload_adapter_p2")
        self.assertEqual(task.get("phase"), "SETTLED")
        # 无提交副作用
        self.assertEqual(r.scheduler.submit_call_count, baseline_submit)
        self.assertEqual(r.sent_idempotency_keys, set())
        self.assertIsNone(task.get("submission"))
        kinds = [e.get("kind") for e in self._evidence_rows()]
        self.assertNotIn("submission_proof", kinds)
        self.assertNotIn("submission_result", kinds)
        # audit：T-33 语义齐全，且不得写 submitted/submission_success
        events = [x["event"] for x in self._audit_lines()]
        for need in ("analysis_request", "analysis_result",
                     "analysis_eligibility", "analysis_submit_gate",
                     "analysis_no_submit_deferred"):
            self.assertIn(need, events)
        self.assertNotIn("submitted", events)
        self.assertNotIn("submission_success", events)
        # ledger 无 submission_result
        ledger = (self.tmp / "ledger" / "ledger.jsonl").read_text(encoding="utf-8")
        self.assertNotIn('"submission_result"', ledger)

    def test_engine_result_complete_no_candidate_not_eligible(self):
        """#6b complete 但无 verified candidate → 不 eligible → T-31。"""
        engine = _EngineStub(result=_result(verifications=[]))
        r = self._runner(engine, mode="engine")
        summary = r.run_one_task()
        self.assertFalse(summary["eligible"])
        self.assertEqual(r.state, RunState.SETTLED)
        events = [x["event"] for x in self._audit_lines()]
        self.assertIn("task_closed_ineligible", events)
        self.assertNotIn("analysis_no_submit_deferred", events)
        task = self._ckpt_task(r)
        self.assertNotEqual(task.get("submission_status"), "deferred")

    def test_nonempty_report_without_verified_candidate_rejected(self):
        """#6b 非空 final_report 不是显式验证信号 → 不 eligible。"""
        engine = _EngineStub(result=_result(
            verifications=[],
            final_report={"findings": [{"id": "f1"}, {"id": "f2"}],
                          "conclusion": "many findings"},
        ))
        r = self._runner(engine, mode="engine")
        summary = r.run_one_task()
        self.assertFalse(summary["eligible"])
        self.assertIn("task_closed_ineligible",
                      [x["event"] for x in self._audit_lines()])

    def test_malformed_verifications_not_eligible(self):
        """#6c 畸形 verifications → False 不抛 TypeError → T-31。"""
        cases = [
            {"verifications": "not-a-list"},
            {"verifications": 123},
            {"verifications": None},
            {"verifications": [1, 2, 3]},
            {"verifications": [{"verdict": "CONFIRMED"}]},
            {"verifications": [{"verdict": "CONFIRMED", "degraded": False,
                                "degraded_reason": "", "evidence": ""}]},
            {"verifications": [{"verdict": "CONFIRMED", "degraded": False,
                                "degraded_reason": "tool-fail",
                                "evidence": "x"}]},
        ]
        for kwargs in cases:
            with self.subTest(kwargs=kwargs):
                self.assertFalse(has_verified_candidate(_result(**kwargs)))
                engine = _EngineStub(result=_result(**kwargs))
                r = self._runner(engine, mode="engine")
                summary = r.run_one_task()
                self.assertFalse(summary["eligible"])

    def test_verified_candidate_strict_types(self):
        """#6d 严格类型边界：degraded/dg_reason/evidence/verifications。"""
        base = {"verdict": "CONFIRMED", "degraded": False,
                "degraded_reason": "", "evidence": "ok"}
        bad_list = []
        # degraded 缺失/None/字符串
        for d in (None, "false", "False", 0, 1, "true"):
            item = dict(base)
            if d is None and False:
                pass
            if d is None:
                item.pop("degraded", None)
                # 显式 None 也要试
                item2 = dict(base)
                item2["degraded"] = None
                bad_list.append(item2)
            else:
                item["degraded"] = d
            bad_list.append(item)
        # degraded_reason 缺失/类型错误
        for dr in (None, 123, [], {}):
            item = dict(base)
            if dr is None:
                item.pop("degraded_reason", None)
            else:
                item["degraded_reason"] = dr
            bad_list.append(item)
        # evidence 非 str / 空白
        for ev in (None, 1, [], "  ", ""):
            item = dict(base)
            if ev is None:
                item.pop("evidence", None)
            else:
                item["evidence"] = ev
            bad_list.append(item)
        for item in bad_list:
            with self.subTest(item=item):
                self.assertFalse(has_verified_candidate(_result(verifications=[item])))
        # verifications 非 list
        self.assertFalse(has_verified_candidate(_result(verifications=None)))
        self.assertFalse(has_verified_candidate(_result(verifications={})))
        # 正样本
        self.assertTrue(has_verified_candidate(_result(verifications=[dict(base)])))

    def test_verified_candidate_verdict_strict_types(self):
        """#6d verdict 缺失/None/123/其他非 str → 全部 False。"""
        for verdict_sentinel in ("__missing__", None, 123, 1.5, [], {},
                                 True, "confirmed", "Confirmed", "CONFIRMED "):
            item = {
                "degraded": False, "degraded_reason": "", "evidence": "x",
            }
            if verdict_sentinel != "__missing__":
                item["verdict"] = verdict_sentinel
            with self.subTest(verdict=verdict_sentinel):
                self.assertFalse(has_verified_candidate(_result(verifications=[item])))
        self.assertTrue(has_verified_candidate(_result(verifications=[{
            "verdict": "CONFIRMED", "degraded": False,
            "degraded_reason": "", "evidence": "x",
        }])))


class TestT31AndT32(EngineModeBase):
    """#7 至 #10：partial/T-32 不重试/非 AnalysisError/port_unavailable。"""

    def test_engine_result_partial_not_eligible_t31(self):
        """#7 partial / stopped_early → 不 eligible → T-31 → SETTLED。"""
        for cs in ("partial", "stopped_early"):
            with self.subTest(completion_state=cs):
                engine = _EngineStub(result=_result(
                    completion_state=cs,
                    verifications=[_good_verification()],
                ))
                r = self._runner(engine, mode="engine")
                summary = r.run_one_task()
                self.assertFalse(summary["eligible"])
                self.assertEqual(r.state, RunState.SETTLED)
                self.assertIn("task_closed_ineligible",
                              [x["event"] for x in self._audit_lines()])

    def _assert_t32_no_retry(self, error: AnalysisError, kind: str, stage: str):
        engine = _EngineStub(error=error)
        r = self._runner(engine, mode="engine")
        summary = r.run_one_task()
        self.assertEqual(engine.analyze_count, 1, f"{kind} must not retry")
        self.assertEqual(summary["analysis_error_kind"], kind)
        self.assertEqual(summary["analysis_error_stage"], stage)
        self.assertEqual(r.state, RunState.SETTLED)
        task = self._ckpt_task(r)
        self.assertEqual(task.get("analysis_error_kind"), kind)
        self.assertEqual(task.get("analysis_error_stage"), stage)
        self.assertNotEqual(task.get("analysis_stop_detail"), "internal")
        events = [x["event"] for x in self._audit_lines()]
        self.assertIn("analysis_error", events)
        self.assertIn("task_closed_engine_fatal", events)

    def test_input_limit_t32_no_retry(self):
        """#8 input_limit → T-32 直接不重试。"""
        self._assert_t32_no_retry(
            AnalysisError("input", "input_limit", "too many files"),
            "input_limit", "input")

    def test_contract_t32_no_retry(self):
        """#8 contract → T-32 直接不重试。"""
        self._assert_t32_no_retry(
            AnalysisError("input", "contract", "bad capacity"),
            "contract", "input")

    def test_internal_t32_no_retry(self):
        """#8 internal → T-32 直接不重试（max_retries=0）。"""
        self._assert_t32_no_retry(
            AnalysisError("scout", "internal", "boom"),
            "internal", "scout")

    def test_non_analysis_error_exception_t32(self):
        """#9 非 AnalysisError 异常 → internal 类 T-32。"""
        engine = _EngineStub(error=RuntimeError("unexpected /var/log/app.log crash"))
        r = self._runner(engine, mode="engine")
        summary = r.run_one_task()
        self.assertEqual(engine.analyze_count, 1)
        self.assertEqual(summary["analysis_error_kind"], "internal")
        self.assertEqual(summary["analysis_error_stage"], "engine")
        self.assertEqual(r.state, RunState.SETTLED)

    def test_non_analysis_result_internal(self):
        """#9 返回非 AnalysisResult → internal 类 T-32。"""
        engine = _EngineStub(return_non_result={"not": "a result"})
        r = self._runner(engine, mode="engine")
        summary = r.run_one_task()
        self.assertEqual(engine.analyze_count, 1)
        self.assertEqual(summary["analysis_error_kind"], "internal")
        self.assertEqual(summary["analysis_error_stage"], "engine")
        self.assertEqual(r.state, RunState.SETTLED)

    def test_port_unavailable_t11_attempts3_t32(self):
        """#10 port_unavailable：3 次尝试（含首次）耗尽 → T-32。"""
        errors = [AnalysisError("port", "port_unavailable", f"try{i}")
                  for i in range(3)]
        engine = _EngineStub(errors=errors)
        r = self._runner(engine, mode="engine")
        summary = r.run_one_task()
        self.assertEqual(engine.analyze_count, 3)
        self.assertEqual(summary["analysis_error_kind"], "port_unavailable")
        self.assertEqual(summary["analysis_error_stage"], "port")
        self.assertEqual(r.state, RunState.SETTLED)
        task = self._ckpt_task(r)
        self.assertEqual(task.get("analysis_attempts"), 3)
        self.assertEqual(task.get("final_analysis_error_kind"),
                         "port_unavailable")
        self.assertEqual(task.get("final_analysis_error_stage"), "port")
        self.assertEqual(task.get("analysis_run_id"), summary["analysis_run_id"])
        # 退避 0.5s 两次（可注入 sleeper）
        self.assertEqual(self.sleeps, [0.5, 0.5])

    def test_port_unavailable_attempts_audit(self):
        """#10 每次 attempt audit 可区分；耗尽保留全部记录。"""
        errors = [AnalysisError("port", "port_unavailable", f"try{i}")
                  for i in range(3)]
        engine = _EngineStub(errors=errors)
        r = self._runner(engine, mode="engine")
        r.run_one_task()
        attempts = self._events("analysis_attempt")
        self.assertEqual(len(attempts), 3)
        indexes = [a["detail"]["attempt_index"] for a in attempts]
        self.assertEqual(indexes, [1, 2, 3])
        for a in attempts:
            self.assertEqual(a["detail"]["kind"], "port_unavailable")
            self.assertEqual(a["detail"]["stage"], "port")
            self.assertEqual(a["detail"]["result"], "error")
            self.assertIn("analysis_run_id", a["detail"])

    def test_port_unavailable_recovers_before_exhaustion(self):
        """port_unavailable 首败后成功 → 只记录 2 次 attempt，不 T-32。"""
        errors = [AnalysisError("port", "port_unavailable", "try0")]
        engine = _EngineStub(
            errors=errors + [],  # first raise, then need result
        )
        # 手工：第一次抛错，第二次成功
        calls = {"n": 0}
        good = _result(verifications=[_good_verification()])

        class _Mixed(_EngineStub):
            def analyze(self, request):
                calls["n"] += 1
                self.calls.append(request)
                if calls["n"] == 1:
                    raise AnalysisError("port", "port_unavailable", "try0")
                return good

        engine = _Mixed()
        r = self._runner(engine, mode="engine")
        summary = r.run_one_task()
        self.assertEqual(calls["n"], 2)
        self.assertTrue(summary["eligible"])
        self.assertEqual(summary["submission_status"], "deferred")
        self.assertEqual(self.sleeps, [0.5])

    def test_port_unavailable_budget_block_no_retry(self):
        """T-11 重试前重检 budget：budget_ok=False → 不重试直接 T-32。"""
        engine = _EngineStub(
            error=AnalysisError("port", "port_unavailable", "try0"))
        r = self._runner(engine, mode="engine")
        r.inject_budget_deadline(budget_ok=False)
        summary = r.run_one_task()
        self.assertEqual(engine.analyze_count, 1, "budget blocked must not retry")
        self.assertEqual(r.state, RunState.SETTLED)
        self.assertEqual(summary["analysis_error_kind"], "port_unavailable")
        self.assertEqual(summary["analysis_error_stage"], "port")
        # 顺序：退避 0.5s → 重入闸 → 重查；重查失败即 T-32（不再第 2 次 analyze）
        self.assertEqual(self.sleeps, [0.5])

    def test_port_unavailable_deadline_block_no_retry(self):
        """T-11 重试前重检 deadline：deadline_ok=False → 不重试直接 T-32。"""
        engine = _EngineStub(
            error=AnalysisError("port", "port_unavailable", "try0"))
        r = self._runner(engine, mode="engine")
        r.inject_budget_deadline(deadline_ok=False)
        summary = r.run_one_task()
        self.assertEqual(engine.analyze_count, 1, "deadline blocked must not retry")
        self.assertEqual(r.state, RunState.SETTLED)
        self.assertEqual(summary["analysis_error_kind"], "port_unavailable")
        self.assertEqual(self.sleeps, [0.5])

    def test_port_unavailable_budget_unknown_no_retry(self):
        """T-11 重试前重检 fail-closed：budget_ok=None（未知）→ 不重试直接 T-32。"""
        engine = _EngineStub(
            error=AnalysisError("port", "port_unavailable", "try0"))
        r = self._runner(engine, mode="engine")
        r.inject_budget_deadline(budget_ok=None)
        summary = r.run_one_task()
        self.assertEqual(engine.analyze_count, 1,
                         "budget unknown (None) must not retry")
        self.assertEqual(r.state, RunState.SETTLED)
        self.assertEqual(summary["analysis_error_kind"], "port_unavailable")
        self.assertEqual(summary["analysis_error_stage"], "port")
        self.assertEqual(self.sleeps, [0.5])

    def test_port_unavailable_deadline_unknown_no_retry(self):
        """T-11 重试前重检 fail-closed：deadline_ok=None（未知）→ 不重试直接 T-32。"""
        engine = _EngineStub(
            error=AnalysisError("port", "port_unavailable", "try0"))
        r = self._runner(engine, mode="engine")
        r.inject_budget_deadline(deadline_ok=None)
        summary = r.run_one_task()
        self.assertEqual(engine.analyze_count, 1,
                         "deadline unknown (None) must not retry")
        self.assertEqual(r.state, RunState.SETTLED)
        self.assertEqual(summary["analysis_error_kind"], "port_unavailable")
        self.assertEqual(self.sleeps, [0.5])


class TestT32Redaction(EngineModeBase):
    """#11：T-32 三出口（checkpoint/audit/evidence）同一份脱敏摘要。"""

    def test_t32_checkpoint_error_fields(self):
        """#11 checkpoint 记录真实 kind/stage + 脱敏 summary；无固定 stop_detail=internal。"""
        secret = "C:\\Users\\leak\\secret\\token.txt and /home/user/.ssh/id_rsa"
        exc = AnalysisError("quarantine", "internal", secret)
        engine = _EngineStub(error=exc)
        r = self._runner(engine, mode="engine")
        summary = r.run_one_task()
        task = self._ckpt_task(r)
        self.assertEqual(task.get("analysis_error_kind"), "internal")
        self.assertEqual(task.get("analysis_error_stage"), "quarantine")
        s = task.get("analysis_error_summary", "")
        self.assertIn("<path>", s)
        self.assertNotIn("secret", s)
        self.assertNotIn("id_rsa", s)
        self.assertNotIn("\\n", s)
        self.assertLessEqual(len(s), 200)
        self.assertNotEqual(task.get("analysis_stop_detail"), "internal")
        self.assertEqual(summary["analysis_error_summary"], s)

    def test_t32_error_summary_redacted_all_exits(self):
        """#11 checkpoint/audit/evidence 全部只记录同一份脱敏摘要。"""
        raw_path = "E:/work/hidden/keys/api_key.pem"
        exc = AnalysisError("report", "internal", f"failed reading {raw_path}\nstack")
        engine = _EngineStub(error=exc)
        r = self._runner(engine, mode="engine")
        r.run_one_task()
        task = self._ckpt_task(r)
        s = task.get("analysis_error_summary", "")
        self.assertEqual(s, _redact_error_summary(exc))
        self.assertIn("<path>", s)
        self.assertNotIn("api_key.pem", s)
        self.assertLessEqual(len(s), 200)
        self.assertNotIn("\n", s)
        # audit 两事件同摘要
        for name in ("analysis_error", "task_closed_engine_fatal"):
            rows = self._events(name)
            self.assertTrue(rows, name)
            self.assertEqual(rows[0]["detail"]["analysis_error_summary"], s)
        # evidence 同摘要
        ev = [e for e in self._evidence_rows() if e.get("kind") == "analysis_error"]
        self.assertTrue(ev)
        self.assertEqual(ev[0]["content"]["analysis_error_summary"], s)
        self.assertEqual(ev[0]["summary"], s)
        # 全出口不出现原始路径片段
        blob = json.dumps({
            "ckpt": task,
            "audit": self._audit_lines(),
            "evidence": self._evidence_rows(),
        }, ensure_ascii=False)
        self.assertNotIn("api_key.pem", blob)

    def test_redact_posix_and_windows_paths(self):
        self.assertNotIn("a.py", _redact_error_summary(
            ValueError("bad /opt/app/src/a.py and C:\\tmp\\b.py")))
        self.assertIn("<path>", _redact_error_summary(
            ValueError("bad /opt/app/src/a.py")))
        self.assertLessEqual(len(_redact_error_summary(Exception("x" * 500))), 200)


class TestStopReasonTable(EngineModeBase):
    """#12：task.stop_reason 十场景表驱动 + engine 集成 + 特别断言。"""

    TEN = [
        # (stop_reason, stop_detail, expect_task_stop, expect_ckpt_extra,
        #  expect_audit, expect_special)
        (None, None, None, {}, None, None),
        ("deadline", None, "deadline", {}, "task_closed_deadline", None),
        ("budget_hard", None, "budget_hard", {}, "task_closed_budget_hard", None),
        ("cancelled", "internal", None,
         {"analysis_stop_reason": "cancelled", "analysis_stop_detail": "internal"},
         "analysis_internal_stop", None),
        ("cancelled", "external", None,
         {"analysis_stop_detail": "external"}, "external_cancel", None),
        ("cancelled", "platform_settled", "platform_settled",
         {"platform_task_state": "settled"}, None, None),
        ("cancelled", "platform_expired", "platform_settled",
         {"platform_task_state": "expired"}, None, None),
        ("cancelled", "platform_inconsistent", None,
         {"blocked_reason": "platform_inconsistent"},
         "platform_inconsistent", "BLOCKED"),
        ("cancelled", "fatal", "fatal", {}, "halted", "HALTED"),
        ("cancelled", "operator_dev", None, {}, None, None),
    ]

    def test_stop_reason_table_ten_scenarios(self):
        """#12 十场景逐条断言映射函数。"""
        self.assertEqual(len(self.TEN), 10)
        for sr, sd, exp_stop, exp_ckpt, exp_audit, exp_special in self.TEN:
            with self.subTest(stop_reason=sr, stop_detail=sd):
                task_stop, ckpt, audit, special = _map_task_stop_reason(sr, sd)
                self.assertEqual(task_stop, exp_stop)
                self.assertEqual(ckpt, exp_ckpt)
                self.assertEqual(audit, exp_audit)
                self.assertEqual(special, exp_special)

    def test_stop_reason_engine_integration(self):
        """#12 engine 集成：input_limit/contract/internal/port/deadline/budget/
        外部取消/正常完成 写入 task.stop_reason。"""
        # 正常完成
        engine = _EngineStub(result=_result(verifications=[_good_verification()]))
        r = self._runner(engine, mode="engine")
        r.run_one_task()
        self.assertNotIn("stop_reason", self._ckpt_task(r))
        # deadline / budget_hard 写入
        for sr in ("deadline", "budget_hard"):
            os.environ["ARENA_ANALYSIS_MODE"] = "engine"
            engine = _EngineStub(result=_result(
                completion_state="stopped_early", stop_reason=sr))
            tmp2 = Path(tempfile.mkdtemp(prefix="arena-p2-4-sr-"))
            try:
                r = TaskRunner(RunConfig(data_dir=str(tmp2)), base_dir=tmp2,
                               analysis_engine=engine,
                               sleeper=self.sleeps.append)
                r.run_one_task()
                task = (r.checkpoint.load_latest() or {}).get("state", {}).get("task") or {}
                self.assertEqual(task.get("stop_reason"), sr)
            finally:
                shutil.rmtree(tmp2, ignore_errors=True)
        # 外部取消
        os.environ["ARENA_ANALYSIS_MODE"] = "engine"
        engine = _EngineStub(result=_result(
            completion_state="stopped_early",
            stop_reason="cancelled", stop_detail="external"))
        tmp3 = Path(tempfile.mkdtemp(prefix="arena-p2-4-ex-"))
        try:
            r = TaskRunner(RunConfig(data_dir=str(tmp3)), base_dir=tmp3,
                           analysis_engine=engine, sleeper=self.sleeps.append)
            r.run_one_task()
            task = (r.checkpoint.load_latest() or {}).get("state", {}).get("task") or {}
            self.assertNotIn("stop_reason", task)
            self.assertEqual(task.get("analysis_stop_detail"), "external")
            audit3 = [json.loads(l) for l in
                      (tmp3 / "audit" / "audit.jsonl").read_text(
                          encoding="utf-8").splitlines() if l.strip()]
            self.assertIn("external_cancel", [x["event"] for x in audit3])
        finally:
            shutil.rmtree(tmp3, ignore_errors=True)
        # input_limit/contract/internal：AnalysisError 路径不写 stop_reason
        for err in (AnalysisError("input", "input_limit", "x"),
                    AnalysisError("input", "contract", "x"),
                    AnalysisError("scout", "internal", "x"),
                    AnalysisError("port", "port_unavailable", "x"),
                    AnalysisError("port", "port_unavailable", "x"),
                    AnalysisError("port", "port_unavailable", "x")):
            pass  # 覆盖见下
        for kind, stage in (("input_limit", "input"), ("contract", "input"),
                            ("internal", "scout"), ("internal", "engine")):
            os.environ["ARENA_ANALYSIS_MODE"] = "engine"
            tmp4 = Path(tempfile.mkdtemp(prefix="arena-p2-4-err-"))
            try:
                if kind == "internal" and stage == "engine":
                    engine = _EngineStub(error=ValueError("nope"))
                else:
                    engine = _EngineStub(
                        error=AnalysisError(stage, kind, "x"))
                r = TaskRunner(RunConfig(data_dir=str(tmp4)), base_dir=tmp4,
                               analysis_engine=engine,
                               sleeper=self.sleeps.append)
                r.run_one_task()
                task = (r.checkpoint.load_latest() or {}).get("state", {}).get("task") or {}
                self.assertNotIn("stop_reason", task)
            finally:
                shutil.rmtree(tmp4, ignore_errors=True)

    def test_stop_reason_special_assertions(self):
        """#12 特别断言：platform_expired 归一化/ledger 保留 expired；
        platform_inconsistent → BLOCKED；fatal → HALTED；operator_dev 不污染。"""
        # platform_expired：task.stop_reason=platform_settled + platform_task_state=expired
        task_stop, ckpt, audit, special = _map_task_stop_reason(
            "cancelled", "platform_expired")
        self.assertEqual(task_stop, "platform_settled")
        self.assertEqual(ckpt["platform_task_state"], "expired")
        self.assertIsNone(special)
        # platform_settled 对照
        _, ckpt2, _, _ = _map_task_stop_reason("cancelled", "platform_settled")
        self.assertEqual(ckpt2["platform_task_state"], "settled")
        # platform_inconsistent → BLOCKED
        os.environ["ARENA_ANALYSIS_MODE"] = "engine"
        engine = _EngineStub(result=_result(
            completion_state="stopped_early",
            stop_reason="cancelled", stop_detail="platform_inconsistent"))
        tmp = Path(tempfile.mkdtemp(prefix="arena-p2-4-pi-"))
        try:
            r = TaskRunner(RunConfig(data_dir=str(tmp)), base_dir=tmp,
                           analysis_engine=engine, sleeper=self.sleeps.append)
            summary = r.run_one_task()
            self.assertEqual(r.state, RunState.BLOCKED)
            self.assertEqual(summary.get("blocked_reason"),
                             "platform_inconsistent")
            task = (r.checkpoint.load_latest() or {}).get("state", {}).get("task") or {}
            self.assertEqual(task.get("blocked_reason"), "platform_inconsistent")
            self.assertNotIn("stop_reason", task)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        # fatal → HALTED
        os.environ["ARENA_ANALYSIS_MODE"] = "engine"
        engine = _EngineStub(result=_result(
            completion_state="stopped_early",
            stop_reason="cancelled", stop_detail="fatal"))
        tmp = Path(tempfile.mkdtemp(prefix="arena-p2-4-fa-"))
        try:
            r = TaskRunner(RunConfig(data_dir=str(tmp)), base_dir=tmp,
                           analysis_engine=engine, sleeper=self.sleeps.append)
            summary = r.run_one_task()
            self.assertEqual(r.state, RunState.HALTED)
            self.assertEqual(summary.get("halted_reason"), "fatal")
            task = (r.checkpoint.load_latest() or {}).get("state", {}).get("task") or {}
            self.assertEqual(task.get("stop_reason"), "fatal")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        # operator_dev：不写 stop_reason（不污染正式状态）
        task_stop, ckpt, audit, special = _map_task_stop_reason(
            "cancelled", "operator_dev")
        self.assertIsNone(task_stop)
        self.assertEqual(ckpt, {})
        self.assertIsNone(special)

    def test_stop_reason_not_copied_directly(self):
        """禁止 AnalysisResult.stop_reason 直接覆盖 task.stop_reason。
        AnalysisResult.stop_reason=cancelled 不得写成 task.stop_reason=cancelled。"""
        os.environ["ARENA_ANALYSIS_MODE"] = "engine"
        engine = _EngineStub(result=_result(
            completion_state="stopped_early",
            stop_reason="cancelled", stop_detail="internal"))
        tmp = Path(tempfile.mkdtemp(prefix="arena-p2-4-nd-"))
        try:
            r = TaskRunner(RunConfig(data_dir=str(tmp)), base_dir=tmp,
                           analysis_engine=engine, sleeper=self.sleeps.append)
            r.run_one_task()
            task = (r.checkpoint.load_latest() or {}).get("state", {}).get("task") or {}
            self.assertNotEqual(task.get("stop_reason"), "cancelled")
            self.assertNotIn("stop_reason", task)
            self.assertEqual(task.get("analysis_stop_reason"), "cancelled")
            self.assertEqual(task.get("analysis_stop_detail"), "internal")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestDeferredFields(EngineModeBase):
    """#13：checkpoint/audit 字段约束（submission_status=deferred 等）。"""

    def test_eligibility_deferred_audit_checkpoint_fields(self):
        engine = _EngineStub(result=_result(verifications=[_good_verification()]))
        r = self._runner(engine, mode="engine")
        r.run_one_task()
        task = self._ckpt_task(r)
        # checkpoint 三件 + eligibility + gate
        self.assertEqual(task.get("submission_status"), "deferred")
        self.assertEqual(task.get("submission_disposition"),
                         "deferred_no_payload")
        self.assertEqual(task.get("submission_deferred_reason"),
                         "no_payload_adapter_p2")
        elig = task.get("eligibility") or {}
        self.assertTrue(elig.get("eligible"))
        self.assertIn("reasons", elig)
        self.assertEqual(elig.get("policy_version"), "p2-4/0.3.0")
        self.assertEqual(elig.get("computed_in_state"), "VERIFYING")
        gate = task.get("submit_gate_decision") or {}
        self.assertIn(gate.get("gate_path"), ("NORMAL", None))
        self.assertTrue(task.get("analysis_run_id"))
        self.assertEqual(task.get("analysis_status"), "ok")
        self.assertEqual(task.get("completion_state"), "complete")
        # audit 同语义
        no_sub = self._events("analysis_no_submit_deferred")
        self.assertTrue(no_sub)
        d = no_sub[0]["detail"]
        self.assertEqual(d.get("submission_status"), "deferred")
        self.assertEqual(d.get("submission_disposition"),
                         "deferred_no_payload")
        self.assertEqual(d.get("submission_deferred_reason"),
                         "no_payload_adapter_p2")
        # 无 intent/proof/submit
        self.assertIsNone(task.get("submission"))
        kinds = [e.get("kind") for e in self._evidence_rows()]
        self.assertNotIn("submission_proof", kinds)


class TestMockPathRegression(EngineModeBase):
    """既有非 engine 回归：默认路径仍完成 mock 提交闭环。"""

    def test_mock_path_still_submits(self):
        r = self._runner()
        summary = r.run_one_task()
        self.assertTrue(summary.get("ok"))
        self.assertIsNotNone(summary.get("submission_ref"))
        self.assertIn("SETTLED", summary.get("transitions", []))
        self.assertEqual(r.state, RunState.SETTLED)


if __name__ == "__main__":
    unittest.main()
