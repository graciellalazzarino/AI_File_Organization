"""C2 orchestrator: runs the stages in order over a frozen scope.

Job lifecycle: created -> scope_confirmed -> collecting -> analyzing -> ready | partial
(cancelled on Ctrl+C, failed on unrecoverable setup errors).
"""

from __future__ import annotations

import time
from pathlib import Path

from . import CONFIG_VERSION, EXTRACTOR_VERSION, PROMPT_VERSION, RULES_VERSION, __version__
from . import ai, extractor, file_analyzer, findings, process_observer, validator
from .models import AnalysisReport, ErrorCode, ScanRequest, ScopePreview, StageError
from .scope import PlannedFile


def run(request: ScanRequest, preview: ScopePreview, planned: list[PlannedFile],
        use_ai: bool = True, model: str = ai.DEFAULT_MODEL, endpoint: str = ai.DEFAULT_ENDPOINT,
        log=print) -> AnalysisReport:
    root = Path(request.authorized_root)
    limits = request.limits
    report = AnalysisReport(request=request, scope=preview, versions={
        "app": __version__, "rules": RULES_VERSION, "extractor": EXTRACTOR_VERSION,
        "prompt": PROMPT_VERSION, "config": CONFIG_VERSION})
    report.job_status = "scope_confirmed"
    if preview.limit_notice:
        report.limitations.append(StageError(code=ErrorCode.LIMIT_EXCEEDED, message=preview.limit_notice))
    for ex in preview.exclusions:
        if ex.code:
            report.limitations.append(StageError(code=ex.code, message=f"{ex.rel_path}: {ex.reason}"))

    try:
        # ------------------------------------------------------- collecting
        report.job_status = "collecting"
        if request.include_processes:
            log("[C3] Capturing process snapshot (read-only)...")
            report.snapshot = process_observer.capture()
            report.timings_s["process_snapshot"] = report.snapshot.duration_s or 0.0

        log(f"[C4] Inventorying {len(planned)} files and verifying duplicates...")
        t = time.perf_counter()
        report.files = file_analyzer.inventory(planned)
        report.duplicate_groups, file_errors = file_analyzer.verify(root, report.files)
        report.timings_s["inventory_and_duplicates"] = round(time.perf_counter() - t, 3)
        report.limitations.extend(file_errors)

        to_extract = [f for f in report.files if f.read_status == "ok" and extractor.should_extract(f)]
        log(f"[C5] Extracting text from {len(to_extract)} supported documents...")
        t = time.perf_counter()
        report.evidence = [extractor.extract(root, f, limits) for f in to_extract]
        report.timings_s["extraction"] = round(time.perf_counter() - t, 3)
        report.limitations.extend(e.error for e in report.evidence if e.error)

        # -------------------------------------------------------- analyzing
        report.job_status = "analyzing"
        files_by_id = {f.file_id: f for f in report.files}
        ev_by_id = {e.file_id: e for e in report.evidence}

        deterministic = []
        if report.snapshot:
            deterministic += findings.process_findings(report.snapshot, limits.top_process_count)
        deterministic += findings.duplicate_findings(report.duplicate_groups, files_by_id)
        deterministic += findings.read_failure_findings(file_errors, report.evidence, files_by_id)
        deterministic += findings.empty_document_findings(report.evidence, files_by_id)
        deterministic, det_problems = validator.validate_deterministic(deterministic)
        report.limitations.extend(det_problems)

        model_recs, rejections = [], []
        ai_ok = False
        readable = [e for e in report.evidence if e.read_status == "ok" and e.char_count > 0]
        if not use_ai:
            report.ai_status = "disabled by user (--no-ai); deterministic partial report"
        elif not readable:
            report.ai_status = "skipped: no readable documents to categorize"
            ai_ok = True
        else:
            client = ai.OllamaClient(endpoint, model)
            gate = client.gate(limits)
            if not gate.ok:
                report.ai_status = f"AI UNAVAILABLE: {gate.reason}"
                report.limitations.append(StageError(code=ErrorCode.MODEL_UNAVAILABLE, message=gate.reason))
            else:
                log(f"[C6] Asking local model '{model}' for category candidates ({len(readable)} docs)...")
                t = time.perf_counter()
                names = {fid: Path(files_by_id[fid].rel_path).name for fid in ev_by_id}
                batch = ai.propose(client, readable, names, request.category_ids, limits, gate.model_digest)
                report.timings_s["model_inference"] = round(time.perf_counter() - t, 3)
                log("[C7] Validating model candidates against evidence...")
                model_recs, rejections = validator.validate_candidates(batch, ev_by_id, files_by_id,
                                                                       request.category_ids)
                hard_failures = [f for f in batch.raw_failures if f.code == ErrorCode.MODEL_UNAVAILABLE]
                report.limitations.extend(hard_failures)
                ai_ok = not hard_failures
                report.ai_status = (f"ran: {len(batch.candidates)} candidates, {len(model_recs)} accepted by "
                                    f"validator, {len(rejections)} rejected; model={model} "
                                    f"digest={(gate.model_digest or 'unknown')[:12]}")

        unsupported = validator.unsupported_file_reviews(report.evidence, files_by_id, set(ev_by_id))
        weights = {f"dup-{g.group_id}": g.redundant_bytes for g in report.duplicate_groups}
        if report.snapshot:
            weights.update({f"proc-{p.pid}": p.memory_bytes or 0 for p in report.snapshot.processes})
        report.recommendations = validator.rank(deterministic + model_recs + unsupported, weights)
        report.rejections = rejections
        report.job_status = "ready" if (ai_ok and not report.limitations) else "partial"
    except KeyboardInterrupt:
        report.job_status = "cancelled"
        report.limitations.append(StageError(code=ErrorCode.LIMIT_EXCEEDED, message="cancelled by user"))
    finally:
        # Transient document text is cleared when the job ends (design 7.3).
        for e in report.evidence:
            e.text = ""
    return report
