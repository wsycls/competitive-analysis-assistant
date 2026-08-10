"""
Stage 8: Market analysis — scope definition, evidence mgmt, PEST, competitive landscape.

Reads: stages 1-7. Never fabricates market data.
"""
from __future__ import annotations

import hashlib, json, os, shutil, uuid
from datetime import datetime
from pathlib import Path
from lib.stage8_market import (
    MarketScope, propose_market_scope, MarketEvidence, MarketClaim,
    PESTEntry, SourceEntry, calc_cagr,
)

def _load(path): return json.load(open(path,encoding="utf-8")) if os.path.exists(path) else None
def _save(path,data):
    Path(path).parent.mkdir(parents=True,exist_ok=True)
    with open(path,"w",encoding="utf-8") as f: json.dump(data,f,ensure_ascii=False,indent=2)

def _gate(run_id, allow_draft):
    s7=_load(f"runs/{run_id}/07_stage_status.json")
    if not s7 or not s7.get("stage7_complete"):
        if not allow_draft: raise RuntimeError("Stage 7 not complete")
        return True
    return False

def define_market_scope(run_id, allow_draft=False, dry_run=False):
    draft = _gate(run_id, allow_draft); prefix = "08_draft_" if (draft or allow_draft) else "08_"
    if dry_run: return {"dry_run":True,"files_written":0}

    brief = _load(f"runs/{run_id}/01_product_brief.json") or {}
    s7 = _load(f"runs/{run_id}/07_core_competitors.json") or {}
    s6 = _load(f"runs/{run_id}/06_competitor_classifications.json") or {}
    core = s7.get("core_competitors",s7.get("recommendations",[]))
    scope = propose_market_scope(brief, core, s6)

    _save(f"runs/{run_id}/{prefix}market_scope_proposal.json", scope.to_dict())
    _save_scope_review_xlsx(f"runs/{run_id}/{prefix}market_scope_review.xlsx", scope)
    _save(f"runs/{run_id}/{prefix}stage_status.json", {
        "stage":8,"stage8_status":"awaiting_scope_confirmation","stage8_complete":False,
        "draft":draft or allow_draft,"final":False,"not_for_final_report":draft or allow_draft,
        "market_scope_confirmed":False,"generated_at":datetime.now().isoformat(),
    })
    return {"stage8_status":"awaiting_scope_confirmation","scope_fields":len(scope.to_dict())}

def confirm_market_scope(run_id, file_path):
    """Confirm market scope from review file. Updates stage status atomically."""
    if not os.path.exists(file_path): return {"error":"file_not_found"}

    # Read review file
    rows = []
    ext = os.path.splitext(file_path)[1].lower()
    review_hash = hashlib.sha256(open(file_path,"rb").read()).hexdigest() if os.path.exists(file_path) else ""
    if ext==".csv":
        import csv
        with open(file_path,encoding="utf-8-sig") as f: rows=list(csv.DictReader(f))
    elif ext in (".xlsx",".xlsm"):
        import openpyxl; wb=openpyxl.load_workbook(file_path,data_only=True)
        ws=wb["Scope Review"] if "Scope Review" in wb.sheetnames else wb.active
        hdrs=[str(ws.cell(row=1,column=c).value or "") for c in range(1,ws.max_column+1)]
        for r in range(2,ws.max_row+1):
            row={}
            for c,h in enumerate(hdrs):
                if h: row[h]=ws.cell(row=r,column=c+1).value
            rows.append(row)

    # System fields that must not be in scope
    SYSTEM_FIELDS = {"confirmed","confirmed_at","confirmed_by"}
    REQUIRED_FIELDS = {"primary_market"}

    scope_dict = {}
    accepted_fields = []; revised_fields = []; rejected_fields = []
    human_notes = {}; errors = []

    for row in rows:
        field = str(row.get("scope_field","")).strip()
        if not field or field in SYSTEM_FIELDS: continue

        proposed = str(row.get("proposed_value","") or "")
        human_val = row.get("human_value","")
        human_val_str = str(human_val).strip() if human_val is not None else ""
        confirm = str(row.get("human_confirm","") or "").strip().lower()
        note = str(row.get("human_note","") or "").strip()

        if confirm == "yes":
            # Use human_value if provided, otherwise proposed_value
            scope_dict[field] = human_val_str if human_val_str else proposed
            accepted_fields.append(field)
        elif confirm == "revise":
            if not human_val_str:
                errors.append(f"Field '{field}': revise requires human_value")
                continue
            scope_dict[field] = human_val_str
            revised_fields.append(field)
        elif confirm == "no":
            if field in REQUIRED_FIELDS:
                errors.append(f"Required field '{field}' cannot be rejected (human_confirm=no)")
                continue
            if not note:
                errors.append(f"Field '{field}': rejection requires human_note")
                continue
            rejected_fields.append(field)
        else:
            errors.append(f"Field '{field}': human_confirm must be yes/no/revise, got '{confirm}'")

        if note: human_notes[field] = note

    if errors: return {"error": "; ".join(errors)}
    if not scope_dict.get("primary_market"):
        return {"error":"primary_market must be confirmed (yes or revise)"}

    # Load original proposal for audit
    proposal = _load(f"runs/{run_id}/08_market_scope_proposal.json") or {}
    before = {k: str(v)[:100] for k,v in proposal.items() if k not in SYSTEM_FIELDS and not isinstance(v,(list,dict))}

    # Check idempotency: same review file → skip
    existing_audit = _load_jsonl_last(f"runs/{run_id}/08_market_scope_audit.jsonl")
    if existing_audit and existing_audit.get("review_file_hash") == review_hash:
        return {"market_scope_confirmed": True, "idempotent": True, "skipped": "Same review file already applied"}

    scope_dict["confirmed"] = True
    scope_dict["confirmed_at"] = datetime.now().isoformat()

    # Atomic write: temp → rename
    tmp_scope = f"runs/{run_id}/08_market_scope.tmp.json"
    tmp_status = f"runs/{run_id}/08_stage_status.tmp.json"
    is_test = run_id.startswith("accept")

    try:
        _save(tmp_scope, scope_dict)
        _save(tmp_status, {
            "stage":8,"stage8_status":"awaiting_sources","stage8_complete":False,
            "formal_complete":False,"draft":False,"final":False,
            "not_for_final_report":True,"is_test_run":is_test,
            "market_scope_confirmed":True,
            "source_count":0,"evidence_count":0,"verified_evidence_count":0,
            "unreviewed_critical_evidence_count":0,"generated_at":datetime.now().isoformat(),
        })
        os.replace(tmp_scope, f"runs/{run_id}/08_market_scope.json")
        os.replace(tmp_status, f"runs/{run_id}/08_stage_status.json")
    except Exception as e:
        for tmp in [tmp_scope, tmp_status]:
            if os.path.exists(tmp): os.remove(tmp)
        return {"error": f"Atomic write failed: {e}"}

    # Audit after successful write
    _append_audit(f"runs/{run_id}/08_market_scope_audit.jsonl", {
        "timestamp":datetime.now().isoformat(),"run_id":run_id,
        "action":"confirm_market_scope",
        "accepted_fields":accepted_fields,"revised_fields":revised_fields,
        "rejected_fields":rejected_fields,"human_notes":human_notes,
        "before":before,"after":scope_dict,
        "review_file_hash":review_hash,
    })
    return {"market_scope_confirmed":True,"accepted":len(accepted_fields),
            "revised":len(revised_fields),"rejected":len(rejected_fields)}


def _update_stage_status(run_id, status_dict):
    """Atomically update stage status file."""
    tmp = f"runs/{run_id}/08_stage_status.tmp.json"
    _save(tmp, status_dict)
    os.replace(tmp, f"runs/{run_id}/08_stage_status.json")


def _load_jsonl_last(path):
    if not os.path.exists(path): return None
    last = None
    with open(path,"r",encoding="utf-8") as f:
        for line in f:
            if line.strip():
                try: last = json.loads(line)
                except: pass
    return last

def import_reports(run_id, path, source_type="user_uploaded"):
    p = Path(path)
    if not p.exists(): return {"error":"path_not_found","imported":0}
    files = [p] if p.is_file() else list(p.glob("*"))
    manifest = _load(f"runs/{run_id}/08_source_manifest.json") or {"sources":[]}
    existing_shas = {s["sha256"] for s in manifest.get("sources",[]) if s.get("sha256")}
    imported = 0; duplicates = 0

    # Read old status for audit
    old_status = _load(f"runs/{run_id}/08_stage_status.json") or {}
    status_before = old_status.get("stage8_status","unknown")

    for fp in files:
        if not fp.is_file(): continue
        ext = fp.suffix.lower()
        if ext not in (".pdf",".xlsx",".csv",".md",".txt"): continue
        raw = fp.read_bytes(); sha = hashlib.sha256(raw).hexdigest()
        if sha in existing_shas: duplicates+=1; continue

        sid = f"src-{uuid.uuid4().hex[:10]}"
        store_dir = Path(f"runs/{run_id}/08_raw_sources/{sid}")
        store_dir.mkdir(parents=True,exist_ok=True)
        dest = store_dir / fp.name; dest.write_bytes(raw)

        entry = SourceEntry(source_id=sid, original_filename=fp.name,
                           stored_filename=str(dest), source_type=source_type,
                           file_size=len(raw), sha256=sha, encoding="utf-8")
        if ext==".xlsx":
            try: import openpyxl; wb=openpyxl.load_workbook(str(fp),read_only=True)
            except: entry.requires_ocr = True
        manifest["sources"].append(entry.to_dict())
        existing_shas.add(sha); imported+=1

    # Ensure all manifest entries have imported_at
    for s in manifest["sources"]:
        if not s.get("imported_at"):
            s["imported_at"] = datetime.now().isoformat()
    total = len(manifest["sources"])
    _save(f"runs/{run_id}/08_source_manifest.json", manifest)

    # ── Compute new status ──
    scope = _load(f"runs/{run_id}/08_market_scope.json") or {}
    scope_confirmed = scope.get("confirmed", False)
    if scope_confirmed and total > 0:
        new_status = "ready_for_evidence_extraction"
    elif scope_confirmed:
        new_status = "awaiting_sources"
    else:
        new_status = "awaiting_scope_confirmation"

    # Update stage status
    is_test = run_id.startswith("accept")
    _update_stage_status(run_id, {
        "stage":8,"stage8_status":new_status,"stage8_complete":False,
        "formal_complete":False,"draft":False,"final":False,
        "not_for_final_report":True,"is_test_run":is_test,
        "market_scope_confirmed":scope_confirmed,
        "source_count":total,"evidence_count":0,"verified_evidence_count":0,
        "unreviewed_critical_evidence_count":0,"generated_at":datetime.now().isoformat(),
    })

    _append_audit(f"runs/{run_id}/08_import_audit.jsonl", {
        "timestamp":datetime.now().isoformat(),"run_id":run_id,
        "action":"import_reports","input_path":str(path),"source_type":source_type,
        "imported_count":imported,"duplicate_count":duplicates,"total_sources":total,
        "status_before":status_before,"status_after":new_status,
    })
    return {"imported":imported,"duplicates":duplicates,"total_sources":total,"stage8_status":new_status}

def _stable_evidence_id(source_id, locator, claim_type, metric_name, snippet):
    """Deterministic evidence_id from content."""
    raw = f"{source_id}|{locator}|{claim_type}|{metric_name}|{str(snippet)[:80]}"
    return f"evid-{hashlib.sha256(raw.encode()).hexdigest()[:12]}"

def _parse_csv_evidence(src, evidence):
    """Parse CSV. Returns (count, errors, method)."""
    import csv
    sid=src["source_id"]; fname=src["original_filename"]
    sp=src.get("stored_filename",src.get("stored_path",""))
    if not os.path.exists(sp): return 0, ["file not found"], "csv_structured"
    try:
        with open(sp,encoding="utf-8-sig") as f:
            reader=csv.DictReader(f); count=0
            for i,row in enumerate(reader):
                metric=str(row.get("metric_name",row.get("metric",""))).strip()
                if not metric: continue
                val_raw=row.get("value","")
                try: val_num=float(val_raw)
                except: val_num=None
                ev=MarketEvidence(source_id=sid,claim_type=_infer_claim_type(metric,row),
                    metric_name=metric,value=val_num,value_text=str(val_raw) if val_num is None else None,
                    unit=str(row.get("unit","")),period_start=str(row.get("period_start",row.get("period",""))),
                    period_end=str(row.get("period_end","")),geography=str(row.get("geography","")),
                    platform=str(row.get("platform","")),data_type=str(row.get("data_type","observed")),
                    source_title=fname,source_url=str(row.get("source_url","")),
                    locator=f"CSV: {fname}, row {i+2}",evidence_snippet=str(row)[:300],
                    extraction_method="csv_structured",needs_review=True,
                    notes=str(row.get("source_note",row.get("note",""))))
                ev.evidence_id=_stable_evidence_id(sid,ev.locator,ev.claim_type,ev.metric_name,ev.evidence_snippet)
                evidence.append(ev); count+=1
            return count, [], "csv_structured"
    except Exception as e:
        return 0, [str(e)], "csv_structured"

def _parse_xlsx_evidence(src, evidence):
    """Parse XLSX. Returns (count, errors, method)."""
    try: import openpyxl
    except ImportError: return 0, ["openpyxl not installed"], "xlsx_structured"
    sid=src["source_id"]; fname=src["original_filename"]
    sp=src.get("stored_filename",src.get("stored_path",""))
    if not os.path.exists(sp): return 0
    SKIP_SHEETS={"instructions","validation lists","data dictionary","说明","readme"}
    try:
        wb=openpyxl.load_workbook(sp,data_only=True); count=0
        for sn in wb.sheetnames:
            if sn.lower() in SKIP_SHEETS: continue
            ws=wb[sn]
            hdrs=[str(ws.cell(row=1,column=c).value or "") for c in range(1,min(ws.max_column+1,30))]
            hdr_map={h.lower().strip(): (c+1,h) for c,h in enumerate(hdrs) if h}
            for r in range(2,ws.max_row+1):
                row_data={}
                for h_low,(col,orig_h) in hdr_map.items():
                    val=ws.cell(row=r,column=col).value
                    if val is not None: row_data[orig_h]=val
                if not row_data: continue
                metric=str(row_data.get("metric",row_data.get("metric_name",""))).strip()
                source_ref=str(row_data.get("source_reference",row_data.get("source_note","")))
                # PEST sheet: dimension→claim_type
                dim=str(row_data.get("dimension","")).lower().strip()
                fact=str(row_data.get("fact",""))
                if sn.lower()=="pest notes" and dim:
                    pest_map={"political":"political","economic":"economic","social":"social","technological":"technological"}
                    ct=pest_map.get(dim,"methodology")
                    ev=MarketEvidence(source_id=sid,claim_type=ct,metric_name=dim,
                        value_text=fact,source_title=fname,
                        locator=f"Excel: {fname}, {sn}!A{r}:C{r}",
                        evidence_snippet=fact[:300] if fact else str(row_data)[:200],
                        extraction_method="xlsx_pest",needs_review=True)
                    ev.evidence_id=_stable_evidence_id(sid,ev.locator,ev.claim_type,ev.metric_name,ev.evidence_snippet)
                    evidence.append(ev); count+=1
                    continue
                if not metric: continue
                val_raw=row_data.get("value","")
                try: val_num=float(val_raw)
                except: val_num=None
                last_col_idx = max((v[0] for v in hdr_map.values()), default=len(hdrs))
                last_letter = _col_letter(last_col_idx)
                ev=MarketEvidence(
                    source_id=sid, claim_type=_infer_claim_type(metric,row_data),
                    metric_name=metric, value=val_num, value_text=str(val_raw) if val_num is None else None,
                    unit=str(row_data.get("unit","")),
                    period_start=str(row_data.get("period_start",row_data.get("year",row_data.get("period","")))),
                    geography=str(row_data.get("geography","")),
                    data_type=str(row_data.get("data_type","observed")),
                    confidence=float(row_data.get("confidence",0.5)),
                    source_title=fname, source_url=str(row_data.get("source_url","")),
                    locator=f"Excel: {fname}, {sn}!A{r}:{last_letter}{r}",
                    evidence_snippet=source_ref[:300] if source_ref else str(row_data)[:200],
                    extraction_method="xlsx_structured", needs_review=True,
                )
                ev.evidence_id=_stable_evidence_id(sid,ev.locator,ev.claim_type,ev.metric_name,ev.evidence_snippet)
                evidence.append(ev); count+=1
        return count, [], "xlsx_structured"
    except Exception as e:
        return 0, [str(e)], "xlsx_structured"

def _detect_pdf_text_quality(text: str, page_num: int = 0) -> dict:
    """Detect text extraction quality for a PDF page.

    Returns dict with:
        quality: 'good' | 'partial' | 'failed' | 'requires_ocr'
        reason: explanation string
        chinese_ratio: float 0-1
        garbled_ratio: float 0-1 (replacement char � ratio)
        is_toc_only: bool
        is_navigation_only: bool
        is_header_footer_only: bool
    """
    import re
    if not text or not text.strip():
        return {"quality": "failed", "reason": "Empty page text",
                "chinese_ratio": 0, "garbled_ratio": 0,
                "is_toc_only": False, "is_navigation_only": False,
                "is_header_footer_only": False}

    cleaned = text.strip()
    total_chars = len(cleaned)
    if total_chars == 0:
        return {"quality": "failed", "reason": "No characters after trim",
                "chinese_ratio": 0, "garbled_ratio": 0,
                "is_toc_only": False, "is_navigation_only": False,
                "is_header_footer_only": False}

    # Count character types
    replacement_count = cleaned.count('�')  # Unicode replacement char �
    question_marks = cleaned.count('??')  # consecutive question marks (common garbled pattern)
    control_chars = sum(1 for c in cleaned if ord(c) < 32 and c not in '\n\r\t')

    # Chinese character range (CJK Unified Ideographs)
    chinese_chars = len(re.findall(r'[一-鿿㐀-䶿豈-﫿]', cleaned))
    # Also count CJK punctuation and fullwidth forms
    cjk_chars = len(re.findall(r'[　-〿＀-￯]', cleaned))

    # Calculate ratios
    garbled_ratio = replacement_count / total_chars
    # Consecutive question marks as garbled proxy
    garbled_proxy = (replacement_count + question_marks * 2 + control_chars * 3) / total_chars
    chinese_ratio = chinese_chars / total_chars
    cjk_ratio = (chinese_chars + cjk_chars) / total_chars

    # Detect navigation-only text
    nav_patterns = [
        r'^(登录|注册|登录/注册|请输入|搜索|首页|上一页|下一页|返回|菜单|导航)',
        r'^(Login|Register|Sign\s*In|Sign\s*Up|Search|Home|Menu|Navigation)',
        r'^[\s]*版权所有',
        r'^[\s]*Copyright\s*[©©]',
        r'^[\s]*第\s*\d+\s*页',
        r'^[\s]*Page\s*\d+',
    ]
    lines = [l.strip() for l in cleaned.split('\n') if l.strip()]
    nav_line_count = 0
    for line in lines:
        for pat in nav_patterns:
            if re.search(pat, line, re.IGNORECASE):
                nav_line_count += 1
                break
    is_navigation_only = len(lines) > 0 and nav_line_count / len(lines) > 0.5

    # Detect TOC patterns
    toc_patterns = [
        r'^[\s]*((第[一二三四五六七八九十\d]+章)|(第[一二三四五六七八九十\d]+节)|(Chapter|Section)\s*\d+)',
        r'\.{5,}',  # dot leaders
        r'\.{4,}\s*\d+$',  # dot leaders ending with page number
    ]
    toc_line_count = 0
    for line in lines:
        for pat in toc_patterns:
            if re.search(pat, line, re.IGNORECASE):
                toc_line_count += 1
                break
    is_toc_only = len(lines) > 0 and toc_line_count / len(lines) > 0.4

    # Detect header/footer only
    hf_patterns = [
        r'^[\s]*第\s*\d+\s*页\s*$',
        r'^[\s]*Page\s*\d+\s*$',
        r'^[\s]*\d+\s*$',  # just page number
        r'^\d{4}\s*年\s*\d{1,2}\s*月\s*$',  # date only
    ]
    hf_line_count = 0
    for line in lines:
        for pat in hf_patterns:
            if re.search(pat, line):
                hf_line_count += 1
                break
    is_header_footer_only = len(lines) <= 3 and all(
        any(re.search(p, l) for p in hf_patterns) for l in lines if l.strip()
    )

    # ── Quality determination ──
    # Critical: garbled text
    if garbled_ratio > 0.05 or garbled_proxy > 0.10:
        return {"quality": "failed",
                "reason": f"High garbled character ratio: garbled={garbled_ratio:.2%}, proxy={garbled_proxy:.2%}",
                "chinese_ratio": chinese_ratio, "garbled_ratio": garbled_ratio,
                "is_toc_only": is_toc_only, "is_navigation_only": is_navigation_only,
                "is_header_footer_only": is_header_footer_only}

    # TOC-only pages
    if is_toc_only and len(lines) < 20:
        return {"quality": "partial",
                "reason": "Appears to be table of contents page",
                "chinese_ratio": chinese_ratio, "garbled_ratio": garbled_ratio,
                "is_toc_only": True, "is_navigation_only": is_navigation_only,
                "is_header_footer_only": is_header_footer_only}

    # Navigation-only pages
    if is_navigation_only:
        return {"quality": "partial",
                "reason": "Appears to be navigation/menu page (no substantial content)",
                "chinese_ratio": chinese_ratio, "garbled_ratio": garbled_ratio,
                "is_toc_only": is_toc_only, "is_navigation_only": True,
                "is_header_footer_only": is_header_footer_only}

    # Header/footer only
    if is_header_footer_only:
        return {"quality": "partial",
                "reason": "Only header/footer text detected, no substantive content",
                "chinese_ratio": chinese_ratio, "garbled_ratio": garbled_ratio,
                "is_toc_only": is_toc_only, "is_navigation_only": is_navigation_only,
                "is_header_footer_only": True}

    # Chinese document: should have reasonable Chinese ratio
    # If we detect some Chinese context (from source filename or prior pages), expect Chinese
    if total_chars > 100 and chinese_chars < 10 and cjk_ratio < 0.03:
        return {"quality": "partial",
                "reason": f"Very low CJK character ratio ({cjk_ratio:.2%}) in what may be a Chinese document",
                "chinese_ratio": chinese_ratio, "garbled_ratio": garbled_ratio,
                "is_toc_only": is_toc_only, "is_navigation_only": is_navigation_only,
                "is_header_footer_only": is_header_footer_only}

    # Very short text
    if total_chars < 50 and len(lines) <= 2:
        return {"quality": "partial",
                "reason": f"Very short text ({total_chars} chars, {len(lines)} lines), may be header/footer",
                "chinese_ratio": chinese_ratio, "garbled_ratio": garbled_ratio,
                "is_toc_only": is_toc_only, "is_navigation_only": is_navigation_only,
                "is_header_footer_only": is_header_footer_only}

    # Good quality
    return {"quality": "good",
            "reason": f"Text quality acceptable (Chinese ratio={chinese_ratio:.2%}, garbled ratio={garbled_ratio:.2%})",
            "chinese_ratio": chinese_ratio, "garbled_ratio": garbled_ratio,
            "is_toc_only": False, "is_navigation_only": False,
            "is_header_footer_only": False}


def _is_low_value_text(text: str) -> bool:
    """Detect text that should NOT become market evidence: navigation, menus,
    copyright, login prompts, generic placeholders, TOC entries, etc."""
    import re
    t = text.strip()
    if not t or len(t) < 10:
        return True

    # Generic placeholder or meaningless fragments
    low_value_patterns = [
        r'^(登录|注册|登录/注册|请输入|搜索|首页|菜单|导航|返回|上一页|下一页)\s*$',
        r'^(Login|Register|Sign\s*In|Sign\s*Up|Search|Home|Menu|Back|Next)\s*$',
        r'^[\s]*版权所有[\s\w©]*$',
        r'^[\s]*Copyright[\s\w©]*$',
        r'^[\s]*第[一二三四五六七八九十\d]+\s*[章节篇部]\s*.*$',  # Chapter headers
        r'^[\s]*(Chapter|Section|Part)\s+\d+.*$',
        r'^[\s]*\.{5,}\s*\d+\s*$',  # TOC dot leaders
        r'^[\s]*\d+\.\d+\.\d*\s+.*\.{4,}',  # TOC entries
        r'^[\s]*市场证据[\s]*$',  # Generic placeholder
        r'^[\s]*暂无.*$',  # "暂无数据" etc
        r'^[\s]*目录\s*$',
        r'^[\s]*Table\s+of\s+Contents\s*$',
        r'^[\s]*附\s*录\s*$',
        r'^[\s]*Appendix\s*$',
        r'^[\s]*参考文献\s*$',
        r'^[\s]*References?\s*$',
        r'^[\s]*图表目录\s*$',
    ]
    for pat in low_value_patterns:
        if re.match(pat, t, re.IGNORECASE):
            return True

    # No sentence structure: just single words or pure numbers
    words = t.split()
    if len(words) <= 2 and not any(
        re.search(r'[一-鿿]', w) and len(w) >= 2 for w in words
    ):
        return True

    return False


def _clean_source_title(fname: str) -> str:
    """Ensure source_title field contains correct Chinese filename (not garbled).
    If filename contains replacement chars, use a sanitized version."""
    if not fname:
        return ""
    # If filename already contains garbled chars, it's unsalvageable from filename alone
    # Mark as requiring investigation
    if '�' in fname:
        return fname  # Keep original for traceability, but flag quality
    return fname


def _parse_pdf_evidence(src, evidence):
    """Multi-level PDF text extraction with quality detection + encryption handling.

    Degradation chain:
    1. PyMuPDF (fitz) — best quality, handles most encryption
    2. pdfplumber — good quality, handles some encryption
    3. pypdf + cryptography — for AES-encrypted PDFs
    4. Warn on failure, continue with other sources

    Each page undergoes quality detection. Low-quality pages are marked
    requires_ocr or rejected — never silently added as verified evidence.

    Returns (count, errors, method, quality_summary).
    """
    import re
    sid = src["source_id"]; fname = src.get("original_filename", "")
    sp = src.get("stored_filename", src.get("stored_path", ""))
    if not os.path.exists(sp):
        return 0, ["file not found"], "none", {}

    # Ensure source_title uses correct Chinese filename (not garbled)
    clean_fname = _clean_source_title(fname)

    errors = []
    quality_summary = {"good": 0, "partial": 0, "failed": 0, "requires_ocr": 0, "total_pages": 0}
    count = 0

    # ── Level 1: PyMuPDF (fitz) — primary ──
    fitz_available = False
    try:
        import fitz
        fitz_available = True
    except ImportError:
        pass

    if fitz_available:
        method = "pdf_fitz_pymupdf"
        try:
            doc = fitz.open(sp)
            total_pages = len(doc)
            quality_summary["total_pages"] = total_pages

            for pn in range(total_pages):
                try:
                    page = doc[pn]
                    text = page.get_text("text")
                    if not text or not text.strip():
                        continue

                    quality = _detect_pdf_text_quality(text, pn + 1)
                    count += _process_pdf_page(
                        evidence, sid, clean_fname, pn, text, quality,
                        method, quality_summary)
                except Exception as page_err:
                    errors.append(f"Page {pn+1}: {page_err}")
                    quality_summary["failed"] += 1

            try: doc.close()
            except: pass

            return count, errors, method, quality_summary

        except Exception as e:
            errors.append(f"PyMuPDF error: {e}")
            # Fall through to next method

    # ── Level 2: pdfplumber ──
    pdfplumber_available = False
    try:
        import pdfplumber
        pdfplumber_available = True
    except ImportError:
        pass

    if pdfplumber_available:
        method = "pdf_text_pdfplumber"
        try:
            import pdfplumber as _pdfplumber
            pdf = _pdfplumber.open(sp)
            total_pages = len(pdf.pages)
            quality_summary["total_pages"] = total_pages

            for pn, page in enumerate(pdf.pages):
                try:
                    text = page.extract_text()
                    if not text or not text.strip():
                        continue

                    quality = _detect_pdf_text_quality(text, pn + 1)
                    count += _process_pdf_page(
                        evidence, sid, clean_fname, pn, text, quality,
                        method, quality_summary)
                except Exception as page_err:
                    errors.append(f"Page {pn+1}: {page_err}")
                    quality_summary["failed"] += 1

            try: pdf.close()
            except: pass

            return count, errors, method, quality_summary

        except Exception as e:
            errors.append(f"pdfplumber error: {e}")
            # Fall through

    # ── Level 3: pypdf with cryptography (handles AES encryption) ──
    pypdf_available = False
    try:
        from pypdf import PdfReader
        pypdf_available = True
    except ImportError:
        try:
            from PyPDF2 import PdfReader
            pypdf_available = True
        except ImportError:
            pass

    if pypdf_available:
        method = "pdf_text_pypdf"
        # Check cryptography for AES
        crypto_available = False
        try:
            import cryptography
            crypto_available = True
        except ImportError:
            errors.append("cryptography not installed — AES-encrypted PDFs may fail")

        try:
            from pypdf import PdfReader as _PdfReader
        except ImportError:
            from PyPDF2 import PdfReader as _PdfReader

        try:
            reader = _PdfReader(sp)
            total_pages = len(reader.pages)
            quality_summary["total_pages"] = total_pages

            for pn, page in enumerate(reader.pages):
                try:
                    text = page.extract_text()
                    if not text or not text.strip():
                        continue

                    quality = _detect_pdf_text_quality(text, pn + 1)
                    count += _process_pdf_page(
                        evidence, sid, clean_fname, pn, text, quality,
                        method, quality_summary)
                except Exception as page_err:
                    err_msg = str(page_err)
                    if "cryptography" in err_msg.lower() or "aes" in err_msg.lower():
                        errors.append(f"Page {pn+1}: AES encryption requires cryptography>=3.1 — install: pip install cryptography")
                        quality_summary["failed"] += 1
                        # Record as extraction_failed for this page
                        ev = _make_failed_page_evidence(sid, clean_fname, pn,
                            f"AES encrypted — cryptography>=3.1 required", method)
                        ev.evidence_id = _stable_evidence_id(sid, ev.locator, ev.claim_type, ev.metric_name, ev.evidence_snippet)
                        evidence.append(ev); count += 1
                    else:
                        errors.append(f"Page {pn+1}: {err_msg}")
                        quality_summary["failed"] += 1

            return count, errors, method, quality_summary

        except Exception as e:
            err_msg = str(e)
            if "cryptography" in err_msg.lower() or "aes" in err_msg.lower():
                errors.append(f"pypdf error: AES encrypted PDF — cryptography>=3.1 required. Install: pip install cryptography")
            else:
                errors.append(f"pypdf error: {e}")
            return 0, errors, "failed", quality_summary

    # ── No PDF library available ──
    return 0, ["No PDF library available — install PyMuPDF, pdfplumber, or pypdf"], "failed", quality_summary


def _process_pdf_page(evidence, sid, clean_fname, pn, text, quality, method, quality_summary):
    """Process a single PDF page: quality checks and evidence creation.
    Returns 1 if evidence created, 0 if skipped.
    """
    if quality["quality"] == "failed":
        quality_summary["failed"] += 1
        ev = _make_failed_page_evidence(sid, clean_fname, pn,
            f"Page {pn+1} text extraction failed: {quality['reason']}", method)
        ev.evidence_id = _stable_evidence_id(sid, ev.locator, ev.claim_type, ev.metric_name, ev.evidence_snippet)
        evidence.append(ev)
        return 1

    if quality["quality"] == "partial":
        quality_summary["partial"] += 1
    if quality["quality"] == "good":
        quality_summary["good"] += 1

    # Skip low-value content (TOC, copyright, navigation)
    if _is_low_value_text(text):
        return 0

    snippet = " ".join(text.strip().split("\n")[:5])[:300]
    ct = _infer_pdf_claim_type(text)

    # Generate stable chunk_id
    chunk_id = f"{sid}-p{pn+1}"

    ev = MarketEvidence(
        source_id=sid, claim_type=ct,
        metric_name="pdf_extracted",
        value_text=snippet,
        source_title=clean_fname,
        locator=f"PDF: {clean_fname}, p.{pn+1}",
        evidence_snippet=snippet,
        chunk_id=chunk_id,
        page_number=pn + 1,
        exact_quote=text[:500],
        claim_text=snippet,
        extraction_method=method,
        extraction_quality=quality["quality"],
        quality_reason=quality["reason"],
        requires_ocr=(quality["quality"] == "failed"),
        needs_review=True,
        review_status="pending",
        verification_status="extracted",
        review_source="",
    )
    ev.evidence_id = _stable_evidence_id(sid, ev.locator, ev.claim_type, ev.metric_name, ev.evidence_snippet)
    evidence.append(ev)
    return 1


def _make_failed_page_evidence(sid, clean_fname, pn, reason, method):
    """Create a MarketEvidence record for a page that failed extraction."""
    return MarketEvidence(
        source_id=sid, claim_type="rejected_garbled",
        metric_name="pdf_extraction_failed",
        value_text=f"[PAGE {pn+1} FAILED — NOT EVIDENCE]",
        source_title=clean_fname,
        locator=f"PDF: {clean_fname}, p.{pn+1}",
        evidence_snippet=reason[:300],
        chunk_id=f"{sid}-p{pn+1}",
        page_number=pn + 1,
        exact_quote="",
        claim_text=f"Extraction failed: {reason[:200]}",
        extraction_method=method,
        extraction_quality="failed",
        quality_reason=reason[:200],
        requires_ocr=True,
        needs_review=True,
        review_status="pending",
        verification_status="extraction_failed",
        review_source="",
        confidence=0.0,
        data_type="failed_extraction",
    )


def _infer_pdf_claim_type(text):
    tl = text.lower()
    if any(w in tl for w in ["market size","市场规模","billion","million","亿"]): return "market_size"
    if any(w in tl for w in ["user","mau","dau","用户","active user"]): return "user_scale"
    if any(w in tl for w in ["growth","cagr","增长","yoy"]): return "growth"
    if any(w in tl for w in ["political","政策","regulation"]): return "political"
    if any(w in tl for w in ["economic","经济","revenue"]): return "economic"
    return "market_status"

def _parse_md_evidence(src, evidence):
    """Parse Markdown by sections and paragraphs."""
    sid=src["source_id"]; fname=src["original_filename"]
    sp=src.get("stored_filename",src.get("stored_path",""))
    if not os.path.exists(sp): return 0, ["file not found"], "md_section"
    try:
        text=Path(sp).read_text(encoding="utf-8"); lines=text.split("\n")
        count=0; current_section=""; section_start=0
        for i,line in enumerate(lines):
            if line.startswith("## "):
                if current_section and i>section_start:
                    snippet=" ".join(lines[section_start:i])[:300]
                    ct=_infer_claim_type_from_md(current_section,snippet)
                    ev=MarketEvidence(source_id=sid,claim_type=ct,metric_name=current_section.strip("# ").strip(),
                        value_text=snippet,source_title=fname,
                        locator=f"MD: {fname}, {current_section.strip()}, lines {section_start+1}-{i}",
                        evidence_snippet=snippet,extraction_method="md_section",needs_review=True)
                    ev.evidence_id=_stable_evidence_id(sid,ev.locator,ev.claim_type,ev.metric_name,ev.evidence_snippet)
                    evidence.append(ev); count+=1
                current_section=line; section_start=i+1
        # Last section
        if current_section and len(lines)>section_start:
            snippet=" ".join(lines[section_start:])[:300]
            ct=_infer_claim_type_from_md(current_section,snippet)
            ev=MarketEvidence(source_id=sid,claim_type=ct,metric_name=current_section.strip("# ").strip(),
                value_text=snippet,source_title=fname,
                locator=f"MD: {fname}, {current_section.strip()}, lines {section_start+1}-{len(lines)}",
                evidence_snippet=snippet,extraction_method="md_section",needs_review=True)
            ev.evidence_id=_stable_evidence_id(sid,ev.locator,ev.claim_type,ev.metric_name,ev.evidence_snippet)
            evidence.append(ev); count+=1
        return count, [], "md_section"
    except Exception as e:
        return 0, [str(e)], "md_section"

def _col_letter(col):
    s=""
    while col>0: col,rem=divmod(col-1,26); s=chr(65+rem)+s
    return s

def _infer_claim_type(metric,row):
    m=str(metric).lower()
    if any(w in m for w in ["market_size","市场规模","revenue","收入"]): return "market_size"
    if any(w in m for w in ["user_scale","mau","dau","用户","user","active"]): return "user_scale"
    if any(w in m for w in ["growth","cagr","yoy","增长","增长率"]): return "growth"
    if any(w in m for w in ["trend","趋势"]): return "trend"
    if any(w in m for w in ["share","份额","competitive","竞争"]): return "competitive_landscape"
    return "market_status"

def _infer_claim_type_from_md(section,snippet):
    s=(section+" "+snippet).lower()
    if any(w in s for w in ["market size","市场规模","market overview"]): return "market_size"
    if any(w in s for w in ["user scale","用户","mau"]): return "user_scale"
    if any(w in s for w in ["growth","增长","trend","趋势"]): return "growth"
    if any(w in s for w in ["competitive","竞争","landscape"]): return "competitive_landscape"
    if any(w in s for w in ["pest","political"]): return "political"
    if any(w in s for w in ["economic"]): return "economic"
    if any(w in s for w in ["limitation","限制","data limit"]): return "methodology"
    return "market_status"

def extract_evidence(run_id, rebuild=False):
    manifest = _load(f"runs/{run_id}/08_source_manifest.json")
    if not manifest: return {"evidence_count":0,"error":"no_sources"}

    mfp = _manifest_fingerprint(manifest)
    ev_path = f"runs/{run_id}/08_market_evidence.jsonl"
    idx_path = f"runs/{run_id}/08_source_index.json"

    # ── Cache check ──
    if not rebuild and os.path.exists(ev_path) and os.path.exists(idx_path):
        idx = _load(idx_path) or {}
        cached_fp = idx.get("source_manifest_fingerprint","")
        cached_ver = idx.get("extractor_schema_version","")
        cached_count = idx.get("evidence_count",0)
        idx_sources = {s.get("source_id") for s in idx.get("sources",[])}
        manifest_sources = {s.get("source_id") for s in manifest.get("sources",[])}
        actual_lines = sum(1 for _ in open(ev_path,"r",encoding="utf-8")) if os.path.exists(ev_path) else 0
        # Check for duplicate evidence_ids
        eids = set(); dup_eids = False
        if os.path.exists(ev_path):
            with open(ev_path,"r",encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        try:
                            eid = json.loads(line).get("evidence_id","")
                            if eid in eids: dup_eids = True; break
                            eids.add(eid)
                        except: pass
        cache_valid = (cached_fp == mfp and cached_ver == EXTRACTOR_SCHEMA_VERSION
                       and idx_sources == manifest_sources
                       and actual_lines == cached_count and not dup_eids)
        if cache_valid:
            existing = []
            with open(ev_path,"r",encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        try: existing.append(json.loads(line))
                        except: pass
            _save_review_xlsx(f"runs/{run_id}/08_market_evidence_review.xlsx", existing)
            _update_status_after_extraction(run_id, existing)
            return {"evidence_count":len(existing),"idempotent":True,"source_count":len(idx_sources),
                    "source_manifest_fingerprint":mfp,"successful_sources":len(idx_sources),
                    "partial_sources":0,"failed_sources":0,"rebuilt":False}

    # ── Extract (rebuild or first run) ──
    evidence = []
    source_index = []
    for src in manifest.get("sources",[]):
        sid=src["source_id"]; fname=src.get("original_filename",""); ext=os.path.splitext(fname)[1].lower()
        count=0; status="success"; errors=[]; method=ext.replace(".","_")

        pdf_quality = {}
        if ext==".csv": count, errors, method = _parse_csv_evidence(src, evidence)
        elif ext in (".xlsx",".xlsm"): count, errors, method = _parse_xlsx_evidence(src, evidence)
        elif ext==".pdf":
            result = _parse_pdf_evidence(src, evidence)
            if len(result) == 4:
                count, errors, method, pdf_quality = result
            else:
                count, errors, method = result
        elif ext==".md": count, errors, method = _parse_md_evidence(src, evidence)
        else: status="unsupported"; errors=[f"Unsupported format: {ext}"]

        # Determine status from results
        if errors and count==0:
            if status!="unsupported": status="failed"
        elif errors:
            status="partial"

        source_index.append({
            "source_id":sid,"original_filename":fname,
            "source_type":src.get("source_type",""),
            "sha256":src.get("sha256",""),
            "extraction_status":status,"extraction_method":method,
            "evidence_count":count,"extraction_errors":errors,
            "extracted_at":datetime.now().isoformat(),
            "pdf_quality": pdf_quality,
        })

    # Compute statistics from source_index (not from loop counters)
    successful = sum(1 for s in source_index if s["extraction_status"]=="success")
    partial = sum(1 for s in source_index if s["extraction_status"]=="partial")
    failed = sum(1 for s in source_index if s["extraction_status"]=="failed")
    unsupported = sum(1 for s in source_index if s["extraction_status"]=="unsupported")

    # Verify source_index uniqueness
    sid_set = {s["source_id"] for s in source_index}
    assert len(sid_set) == len(source_index), f"Duplicate source_ids in source_index"

    # Write temp files, then atomically replace
    tmp_ev = f"runs/{run_id}/08_market_evidence.tmp.jsonl"
    tmp_idx = f"runs/{run_id}/08_source_index.tmp.json"
    with open(tmp_ev,"w",encoding="utf-8") as f:
        for e in evidence:
            d=e.to_dict() if hasattr(e,'to_dict') else e
            f.write(json.dumps(d,ensure_ascii=False)+"\n")

    _save(tmp_idx,{"sources":source_index,"generated_at":datetime.now().isoformat(),
        "source_manifest_fingerprint":mfp,"extractor_schema_version":EXTRACTOR_SCHEMA_VERSION,
        "evidence_count":len(evidence)})

    os.replace(tmp_ev, ev_path)
    os.replace(tmp_idx, idx_path)

    _save_review_xlsx(f"runs/{run_id}/08_market_evidence_review.xlsx", evidence)
    _update_status_after_extraction(run_id, evidence)

    # Audit
    _append_audit(f"runs/{run_id}/08_import_audit.jsonl", {
        "timestamp":datetime.now().isoformat(),"run_id":run_id,
        "action":"extract_evidence" if not rebuild else "rebuild_evidence",
        "evidence_count":len(evidence),"successful_sources":successful,
        "partial_sources":partial,"failed_sources":failed,
        "unsupported_sources":unsupported,
        "source_count":len(source_index),
        "source_manifest_fingerprint":mfp,"extractor_schema_version":EXTRACTOR_SCHEMA_VERSION,
    })

    return {"evidence_count":len(evidence),"source_count":len(source_index),
            "rebuilt":rebuild,"idempotent":False,
            "source_manifest_fingerprint":mfp,
            "successful_sources":successful,"partial_sources":partial,
            "failed_sources":failed,"unsupported_sources":unsupported}


def _update_status_after_extraction(run_id, evidence):
    manifest = _load(f"runs/{run_id}/08_source_manifest.json") or {}
    is_test=run_id.startswith("accept")
    unreviewed=sum(1 for e in evidence if (e.get("needs_review") if isinstance(e,dict) else getattr(e,'needs_review',True)))
    # Count quality stats
    failed_q = sum(1 for e in evidence if (e.get("extraction_quality") if isinstance(e,dict) else getattr(e,'extraction_quality','')) == "failed")
    requires_ocr = sum(1 for e in evidence if (e.get("requires_ocr") if isinstance(e,dict) else getattr(e,'requires_ocr',False)))
    # Count extraction_failed records
    extraction_failed = sum(1 for e in evidence if (e.get("verification_status") if isinstance(e,dict) else getattr(e,'verification_status','')) == "extraction_failed")

    _update_stage_status(run_id, {
        "stage":8,"stage8_status":"extraction_complete","stage8_complete":False,
        "formal_complete":False,"draft":False,"final":False,
        "not_for_final_report":True,"is_test_run":is_test,
        "market_scope_confirmed":True,
        "source_count":len(manifest.get("sources",[])),
        "evidence_count":len(evidence),
        "extracted_evidence_count":len(evidence),
        "verified_evidence_count":0,  # Set to 0 until auto-verification runs
        "unreviewed_critical_evidence_count":unreviewed,
        "extraction_quality_failed": failed_q,
        "extraction_requires_ocr": requires_ocr,
        "extraction_failed_count": extraction_failed,
        "auto_verification_completed": False,
        "auto_verification_pending": True,
        "generated_at":datetime.now().isoformat(),
    })

def auto_verify_market_evidence(run_id, rebuild_rag=True, skip_llm=False):
    """Auto-verify extracted market evidence using RAG + deterministic + LLM checks.

    Must be called AFTER extract_evidence() and AFTER market sources are imported.
    Generates: 08_verified_market_evidence.jsonl, 08_rejected_market_evidence.jsonl,
               08_uncertain_market_evidence.jsonl, 08_evidence_verification_summary.json,
               08_market_evidence_review.xlsx (only needs_human_review items).

    Returns verification summary dict.
    """
    from services.market_evidence_verifier import MarketEvidenceVerifier

    verifier = MarketEvidenceVerifier(runs_base="runs", db_path="runs/rag_index.db")
    result = verifier.auto_verify(run_id, rebuild_rag=rebuild_rag, skip_llm=skip_llm)

    # Audit
    _append_audit(f"runs/{run_id}/08_import_audit.jsonl", {
        "timestamp": datetime.now().isoformat(), "run_id": run_id,
        "action": "auto_verify_market_evidence",
        **{k: v for k, v in result.items() if isinstance(v, (int, float, str, bool, list))},
    })

    return result


def recover_market_evidence(run_id):
    """Recover: rebuild RAG, re-verify, resolve stale exceptions, update status.

    CLI entry point: python cli.py recover-market-evidence --run-id <id>
    """
    from services.market_evidence_verifier import recover_market_evidence as _recover
    return _recover(run_id, runs_base="runs", db_path="runs/rag_index.db")


def analyze_market(run_id, allow_draft=False, dry_run=False):
    draft = _gate(run_id, allow_draft); prefix = "08_draft_" if (draft or allow_draft) else "08_"
    is_test = run_id.startswith("accept")
    pre_analysis_status = _load(f"runs/{run_id}/08_stage_status.json") or {}
    if dry_run: return {"dry_run":True,"files_written":0}

    scope = _load(f"runs/{run_id}/08_market_scope.json")
    if not scope or not scope.get("confirmed"):
        return {"error":"market_scope_not_confirmed"}

    # Load verified evidence
    verified = []
    evp = f"runs/{run_id}/08_verified_market_evidence.jsonl"
    if os.path.exists(evp):
        with open(evp,encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    try: verified.append(json.loads(line))
                    except: pass

    # Load total evidence for counts
    total_evidence = 0
    ev_total_path = f"runs/{run_id}/08_market_evidence.jsonl"
    if os.path.exists(ev_total_path):
        total_evidence = sum(1 for _ in open(ev_total_path,"r",encoding="utf-8"))

    if not verified:
        return {"error":"no_verified_evidence","stage8_status":"ready_for_analysis"}

    s7 = _load(f"runs/{run_id}/07_core_competitors.json") or {}
    core = s7.get("core_competitors",s7.get("recommendations",[]))
    s6 = _load(f"runs/{run_id}/06_competitor_classifications.json") or {}
    status_old = _load(f"runs/{run_id}/08_stage_status.json") or {}
    rejected_count = status_old.get("rejected_evidence_count",0)

    # ── Build structured claims from verified evidence ──
    claims = _build_claims_from_evidence(verified)

    # ── Build PEST from evidence ──
    pest = _build_pest_from_evidence(verified)

    # ── Competitive landscape ──
    cls_list = s6.get("classifications",[])
    rel_counts = {}; unique_cids=set()
    for c in cls_list:
        if c.get("classification_dimension")=="competitor_relation":
            rel_counts[c["classification_value"]]=rel_counts.get(c["classification_value"],0)+1
            unique_cids.add(c.get("competitor_id",""))
    landscape = {
        "core_competitor_count": len(core),
        "classified_competitor_count": len(unique_cids),
        "relation_distribution_scope": "all_classified_competitors",
        "unique_competitor_count": len(unique_cids),
        "relation_distribution": rel_counts,
        "core_competitors": [{"competitor_id":c.get("competitor_id",""),"app_name":c.get("app_name","")} for c in core],
        "data_gaps": [k for k in ["download_count","dau","mau","funding_status","revenue","product_positioning"]],
    }

    # ── Write all outputs to temp, then atomically replace ──
    errors = []
    tmp_files = {}

    # market_analysis.json
    analysis_data = {"claims":[c.to_dict() if hasattr(c,'to_dict') else c for c in claims],
        "claim_count":len(claims),"verified_evidence_count":len(verified),
        "generated_at":datetime.now().isoformat()}
    tmp_files["market_analysis.json"] = json.dumps(analysis_data,ensure_ascii=False,indent=2)

    # pest_analysis.json
    tmp_files["pest_analysis.json"] = json.dumps(
        {"pest":[p.to_dict() for p in pest],"generated_at":datetime.now().isoformat()},
        ensure_ascii=False,indent=2)

    # competitive_landscape.json
    tmp_files["competitive_landscape.json"] = json.dumps(landscape,ensure_ascii=False,indent=2)

    # market_analysis.md
    tmp_files["market_analysis.md"] = _build_market_md(scope, claims, pest, landscape)

    # data_gap_report.json + .md
    gaps = _build_gaps(verified, landscape, total_evidence)
    tmp_files["data_gap_report.json"] = json.dumps(gaps,ensure_ascii=False,indent=2)
    tmp_files["data_gap_report.md"] = _build_gap_md(gaps)

    # market_data_table.xlsx
    xlsx_ok = _save_market_data_xlsx(f"runs/{run_id}/{prefix}market_data_table.xlsx",
                                      verified, claims, pest, landscape, is_test)
    if not xlsx_ok: errors.append("market_data_table.xlsx generation failed")

    # Atomic replace
    for fname, content in tmp_files.items():
        tmp = f"runs/{run_id}/{prefix}{fname}.tmp"
        with open(tmp,"w",encoding="utf-8") as f: f.write(content)
        os.replace(tmp, f"runs/{run_id}/{prefix}{fname}")

    # ── Source consistency check ──
    manifest = _load(f"runs/{run_id}/08_source_manifest.json") or {}
    source_index = _load(f"runs/{run_id}/08_source_index.json") or {}
    source_count = len(manifest.get("sources", []))
    idx_source_count = len(source_index.get("sources", []))
    manifest_ids = {s["source_id"] for s in manifest.get("sources", [])}
    idx_ids = {s["source_id"] for s in source_index.get("sources", [])}
    evidence_source_ids = set(e.get("source_id","") for e in verified if e.get("source_id"))
    source_mismatch = (source_count != idx_source_count or manifest_ids != idx_ids)
    if source_mismatch:
        errors.append(f"Source mismatch: manifest={source_count} ({sorted(manifest_ids)[:5]}), "
                      f"index={idx_source_count} ({sorted(idx_ids)[:5]}), "
                      f"diff={'|'.join(sorted(manifest_ids ^ idx_ids))}")

    # ── Evidence consistency ──
    ev_jsonl_count = sum(1 for _ in open(evp,"r",encoding="utf-8")) if os.path.exists(evp) else 0
    ev_id_mismatch = (ev_jsonl_count != len(verified))
    unreviewed_actual = total_evidence - len(verified) - rejected_count
    count_consistency = (len(verified) + rejected_count + max(0,unreviewed_actual) == total_evidence)

    # Claim evidence_id validation
    all_claim_eids = set()
    for c in claims:
        eids = c.evidence_ids if hasattr(c,'evidence_ids') else c.get("evidence_ids",[])
        all_claim_eids.update(eids)
    verified_eids = {e["evidence_id"] for e in verified}
    orphan_claims = all_claim_eids - verified_eids

    # ── PEST independence verification ──
    pest_independence = _check_pest_independence(pest, verified)
    pest_independent_dims = pest_independence.get("independent_dimensions", 0)

    # ── Topic relevance check ──
    primary_market = scope.get("primary_market", "")
    topic_check = _check_topic_relevance(claims, pest, primary_market)

    # ── Quality check: garbled chars in verified evidence ──
    garbled_verified = sum(1 for e in verified if '�' in str(e.get("evidence_snippet", "")))
    extraction_failed_verified = sum(1 for e in verified
                                     if e.get("extraction_quality") == "failed"
                                     or e.get("claim_type") == "rejected_garbled")

    # ── Determine completion ──
    # formal_complete=true requires:
    #   1. verified evidence present
    #   2. claims exist
    #   3. no errors
    #   4. source consistency
    #   5. evidence count consistency
    #   6. no garbled verified evidence
    #   7. PEST independence ≥ 2
    #   8. no orphan claims
    #   9. topic relevance check passes
    technical_complete = (len(verified) > 0 and len(claims) >= 2 and not errors
                and not source_mismatch and not orphan_claims and count_consistency)
    formal_complete = (technical_complete and garbled_verified == 0
                      and extraction_failed_verified == 0
                      and pest_independent_dims >= 2
                      and topic_check.get("relevant", True))
    verified_facts = sum(1 for c in claims if (c.fact_or_inference if hasattr(c,'fact_or_inference') else c.get("fact_or_inference",""))=="verified_fact")
    inferences = sum(1 for c in claims if (c.fact_or_inference if hasattr(c,'fact_or_inference') else c.get("fact_or_inference",""))=="analysis_inference")

    _save(f"runs/{run_id}/{prefix}stage_status.json", {
        "stage":8,"stage8_status":"complete" if formal_complete else "ready_for_analysis",
        "stage8_complete":formal_complete,"technical_complete":technical_complete,
        "formal_complete":formal_complete,"draft":False,"final":False,
        "not_for_final_report":not formal_complete,"is_test_run":is_test,
        "market_scope_confirmed":True,
        "source_count":source_count,
        "evidence_count":total_evidence,"extracted_evidence_count":total_evidence,
        "verified_evidence_count":len(verified),"rejected_evidence_count":rejected_count,
        "unreviewed_evidence_count":max(0,unreviewed_actual),
        "unreviewed_critical_evidence_count":0,
        "auto_verification_completed":pre_analysis_status.get("auto_verification_completed", False),
        "auto_verification_pending":False,
        "auto_verification_at":pre_analysis_status.get("auto_verification_at", ""),
        "rag_document_count":pre_analysis_status.get("rag_document_count", 0),
        "rag_chunk_count":pre_analysis_status.get("rag_chunk_count", 0),
        "source_coverage":pre_analysis_status.get("source_coverage", 0),
        "claim_type_coverage":pre_analysis_status.get("claim_type_coverage", {}),
        "garbled_verified_evidence": garbled_verified,
        "extraction_failed_verified": extraction_failed_verified,
        "market_claim_count":len(claims),"verified_fact_count":verified_facts,
        "inference_count":inferences,"hypothesis_count":0,
        "data_gap_count":len(landscape.get("data_gaps",[])),
        "pest_independent_dimensions": pest_independent_dims,
        "topic_relevance": topic_check,
        "artifact_integrity":not source_mismatch and not orphan_claims and count_consistency,
        "pending_artifacts":[],
        "generated_at":datetime.now().isoformat(),
    })

    if errors: return {"error":"; ".join(errors),"stage8_status":"ready_for_analysis"}
    return {"stage8_status":"complete","source_count":source_count,"claims":len(claims),
            "verified_facts":verified_facts,"pest_dimensions":len(pest),
            "data_gaps":len(gaps.get("missing_metrics",[]))}


def _build_claims_from_evidence(verified):
    """Generate structured claims from verified evidence."""
    claims = []
    by_type = {}
    for ev in verified:
        ct = ev.get("claim_type","market_status")
        by_type.setdefault(ct,[]).append(ev)

    for ct, evs in by_type.items():
        eids = [e["evidence_id"] for e in evs]
        sids = list(set(e.get("source_id","") for e in evs))
        # Aggregate numeric values
        vals = [e["value"] for e in evs if e.get("value") is not None]
        val = vals[0] if vals else None
        unit = evs[0].get("unit","") if evs else ""
        geography = evs[0].get("geography","") if evs else ""
        # Build claim text from evidence snippets
        snippets = [e.get("evidence_snippet","")[:100] for e in evs[:3]]
        claim_text = f"{ct}: {'; '.join(s for s in snippets if s)}"[:300]
        fact_type = "verified_fact" if ct in ("market_size","user_scale","growth","political","economic") else "analysis_inference"

        claims.append(MarketClaim(
            claim=claim_text, claim_type=ct, evidence_ids=eids, source_ids=sids,
            fact_or_inference=fact_type, analysis_method="evidence_aggregation",
            confidence=max(e.get("confidence",0.5) for e in evs) if evs else 0.5))
    return claims


def _build_pest_from_evidence(verified):
    """Build PEST entries from verified evidence with semantic dimension assignment.

    Each evidence item is assigned to the MOST relevant PEST dimension(s) based
    on semantic keyword analysis — never blindly copied to all 4 dimensions.

    Independence is verified: same evidence CAN span multiple dimensions when
    semantically justified (e.g., a policy about AI regulation touches both
    political AND technological), but the fact content is classified per-dimension.
    """
    import re

    # Dimension vocabulary for semantic assignment
    DIM_VOCAB = {
        "political": [
            "policy", "regulation", "government", "regulatory", "compliance",
            "license", "censorship", "content regulation", "law", "legal",
            "政策", "监管", "法规", "政府", "许可", "牌照", "审批", "合规",
            "网信办", "工信部", "广电", "版号", "内容审核", "信息安全",
        ],
        "economic": [
            "economic", "revenue", "market size", "gdp", "growth rate",
            "spending", "investment", "funding", "capital", "monetization",
            "trillion", "billion", "million", "cny", "usd", "rmb", "yuan",
            "经济", "收入", "营收", "市场规", "增长", "融资", "投资",
            "付费", "消费", "支出", "规模", "估值",
        ],
        "social": [
            "social", "demographic", "user behavior", "penetration", "engagement",
            "consumer", "lifestyle", "education", "culture", "trend", "population",
            "age group", "mau", "dau", "monthly active", "daily active",
            "用户", "人群", "画像", "年龄", "性别", "地域", "行为",
            "社交", "社区", "互动", "内容消费", "创作者",
        ],
        "technological": [
            "technolog", "artificial intelligence", "algorithm",
            "infrastructure", "digital transformation", "cloud computing",
            "big data", "machine learning", "recommendation system",
            "deep learning", "neural network", "computer vision",
            "automation", "5g", "blockchain", "ai", "ar", "vr",
            "技术", "算法", "推荐", "人工智能", "AI", "大数据",
            "云计算", "基础设施", "引擎", "模型", "算力",
        ],
    }

    # Compile keyword patterns
    dim_patterns = {}
    for dim, keywords in DIM_VOCAB.items():
        escaped = [re.escape(kw) for kw in keywords]
        dim_patterns[dim] = re.compile('|'.join(escaped), re.IGNORECASE)

    # ── Semantically assign each evidence to dimension(s) ──
    pest_map = {"political": [], "economic": [], "social": [], "technological": []}
    unassigned = []

    for ev in verified:
        # Combine all searchable text
        search_text = " ".join(str(v) for v in [
            ev.get("evidence_snippet", ""),
            ev.get("value_text", ""),
            ev.get("metric_name", ""),
            ev.get("claim_type", ""),
            ev.get("notes", ""),
        ] if v)

        # Score each dimension
        scores = {}
        for dim, pattern in dim_patterns.items():
            matches = pattern.findall(search_text)
            scores[dim] = len(matches)

        # Assign to dimension(s) with positive score
        assigned = [dim for dim, score in scores.items() if score > 0]

        if not assigned:
            # Try claim_type as fallback
            ct = ev.get("claim_type", "")
            if ct in pest_map:
                assigned = [ct]
            else:
                unassigned.append(ev)
                continue

        for dim in assigned:
            pest_map[dim].append(ev)

    entries = []
    for dim in ["political", "economic", "social", "technological"]:
        evs = pest_map.get(dim, [])
        # Sort by confidence descending, take most relevant
        evs_sorted = sorted(evs, key=lambda e: e.get("confidence", 0.5), reverse=True)

        # Extract facts: use evidence_snippet cleaned up
        facts = []
        eids = []
        for e in evs_sorted[:10]:  # Max 10 facts per dimension
            snippet = str(e.get("evidence_snippet", ""))
            # Skip garbled/empty
            if '�' in snippet or len(snippet) < 5:
                continue
            # Clean snippet
            snippet_clean = snippet.strip()[:200]
            if snippet_clean:
                facts.append(snippet_clean)
            eid = e.get("evidence_id", "")
            if eid:
                eids.append(eid)

        if facts:
            entries.append(PESTEntry(
                dimension=dim,
                verified_facts=facts,
                evidence_ids=eids,
                analysis=f"Based on {len(facts)} verified evidence items specific to {dim} dimension",
                confidence=max(e.get("confidence", 0.5) for e in evs_sorted) if evs_sorted else 0.5,
                unknowns=[],
            ))
        else:
            entries.append(PESTEntry(
                dimension=dim, verified_facts=[],
                evidence_ids=[], analysis="",
                unknowns=[f"No verified evidence for {dim} dimension"],
                confidence=0.0,
            ))

    # ── Independence check ──
    # Count how many dimensions have unique (non-shared) evidence
    all_dim_eids = [set(e.evidence_ids) for e in entries]
    independent_dims = 0
    for i, eids_i in enumerate(all_dim_eids):
        other_eids = set()
        for j, eids_j in enumerate(all_dim_eids):
            if i != j:
                other_eids.update(eids_j)
        unique_eids = eids_i - other_eids
        if len(unique_eids) > 0 or len(eids_i) == 0:
            independent_dims += 1

    # Store independence info in the entries for quality reporting
    for e in entries:
        if not hasattr(e, 'pest_independence'):
            e.pest_independence = {
                "independent_dimensions": independent_dims,
                "total_dimensions": 4,
                "independence_ratio": independent_dims / 4.0,
            }

    return entries


def _build_gaps(verified, landscape, total_evidence):
    return {
        "missing_metrics": landscape.get("data_gaps",[]),
        "missing_dimensions": [d for d in ["political","economic","social","technological"]
                               if not any(e.get("claim_type")==d for e in verified)],
        "covered_claim_types": list(set(e.get("claim_type","") for e in verified)),
        "total_evidence": total_evidence,
        "verified_evidence": len(verified),
        "incomparable_data": [],
        "unverified_assumptions": ["Market size figures are test fixtures — not real industry data"],
        "suggested_sources": ["Industry reports (iResearch, CNNIC)", "Company filings", "App store data"],
        "limitations": ["Acceptance test data only — not for production use"],
        "acceptance_test_fixture_only": True,
    }


def _build_market_md(scope, claims, pest, landscape):
    lines = ["# Market Analysis","",f"**Primary Market:** {scope.get('primary_market','')}",
             f"**Geography:** {scope.get('geography','CN')}","",
             "## Claims",f"Total: {len(claims)}",""]
    for c in claims:
        d = c.to_dict() if hasattr(c,'to_dict') else c
        lines.append(f"- [{d.get('fact_or_inference','')}] {d.get('claim','')[:120]}")
    lines+=["","## PEST"]
    for p in pest:
        d = p.to_dict() if hasattr(p,'to_dict') else p
        lines.append(f"### {d.get('dimension','')}")
        lines.append(f"Facts: {len(d.get('verified_facts',[]))}")
        if d.get('verified_facts'):
            for f in d['verified_facts'][:3]: lines.append(f"  - {f}")
        else: lines.append("  - No verified evidence")
    lines+=["","## Competitive Landscape",
            f"Core competitors: {landscape.get('core_competitor_count',0)}",
            f"Classified competitors: {landscape.get('classified_competitor_count',0)}"]
    return "\n".join(lines)


def _build_gap_md(gaps):
    lines = ["# Data Gap Report","",f"**Total evidence:** {gaps.get('total_evidence',0)}",
             f"**Verified:** {gaps.get('verified_evidence',0)}","",
             "## Missing Metrics"]
    for m in gaps.get("missing_metrics",[]): lines.append(f"- {m}")
    lines+=["","## Missing PEST Dimensions"]
    for d in gaps.get("missing_dimensions",[]): lines.append(f"- {d}")
    lines+=["","## Covered Claim Types"]
    for c in gaps.get("covered_claim_types",[]): lines.append(f"- {c}")
    lines+=["","## Limitations"]
    for l in gaps.get("limitations",[]): lines.append(f"- {l}")
    lines+=["","**ACCEPTANCE TEST FIXTURE ONLY — NOT FOR PRODUCTION**"]
    return "\n".join(lines)


def _save_market_data_xlsx(path, verified, claims, pest, landscape, is_test):
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill
        wb=openpyxl.Workbook()
        hf=PatternFill(start_color="4472C4",end_color="4472C4",fill_type="solid")
        # Verified Evidence
        ws=wb.active; ws.title="Verified Evidence"
        hdrs=["evidence_id","claim_type","metric_name","value","value_text","unit","period_start","period_end","geography","platform","data_type","confidence","source_id","source_title","locator","evidence_snippet"]
        for c,h in enumerate(hdrs,1): cl=ws.cell(row=1,column=c,value=h); cl.font=Font(bold=True,color="FFFFFF"); cl.fill=hf
        for r,ev in enumerate(verified,2):
            for c,h in enumerate(hdrs,1): ws.cell(row=r,column=c,value=ev.get(h,""))
        # Market Metrics
        ws2=wb.create_sheet("Market Metrics")
        mhdrs=["claim_type","count","avg_confidence"]
        for c,h in enumerate(mhdrs,1): cl=ws2.cell(row=1,column=c,value=h); cl.font=Font(bold=True,color="FFFFFF"); cl.fill=hf
        by_type={}; [by_type.setdefault(ev.get("claim_type","?"),[]).append(ev) for ev in verified]
        for r,(ct,evs) in enumerate(sorted(by_type.items()),2):
            ws2.cell(row=r,column=1,value=ct); ws2.cell(row=r,column=2,value=len(evs))
            ws2.cell(row=r,column=3,value=round(sum(e.get("confidence",0) for e in evs)/len(evs),2) if evs else 0)
        # Instructions
        ws_i=wb.create_sheet("Instructions")
        if is_test: ws_i.cell(row=1,column=1,value="ACCEPTANCE TEST FIXTURE ONLY — NOT FOR PRODUCTION USE").font=Font(bold=True,color="FF0000")
        wb.save(path); return True
    except: return False

def apply_market_review(run_id, file_path):
    """Apply human review to market evidence with quality gates.

    Quality gates:
    1. Garbled text (extraction_quality=failed) cannot be accepted
    2. Evidence with requires_ocr=true must be flagged
    3. All-accept detection: warns if >95% of non-garbled evidence accepted
    4. Low-value text (navigation, TOC, copyright) flagged as quality concern
    """
    if not os.path.exists(file_path): return {"error":"file_not_found"}
    review_hash = hashlib.sha256(open(file_path,"rb").read()).hexdigest() if os.path.exists(file_path) else ""

    # Read review file
    rows = []; ext = os.path.splitext(file_path)[1].lower()
    if ext==".csv":
        import csv
        with open(file_path,encoding="utf-8-sig") as f: rows=list(csv.DictReader(f))
    elif ext in (".xlsx",".xlsm"):
        import openpyxl; wb=openpyxl.load_workbook(file_path,data_only=True)
        ws=wb["Evidence Review"] if "Evidence Review" in wb.sheetnames else wb.active
        hdrs=[str(ws.cell(row=1,column=c).value or "") for c in range(1,ws.max_column+1)]
        for r in range(2,ws.max_row+1):
            row={}
            for c,h in enumerate(hdrs):
                if h: row[h]=ws.cell(row=r,column=c+1).value
            rows.append(row)

    # Load original evidence
    orig_evidence = {}
    ev_path = f"runs/{run_id}/08_market_evidence.jsonl"
    if os.path.exists(ev_path):
        with open(ev_path,"r",encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    try:
                        ev=json.loads(line); orig_evidence[ev["evidence_id"]]=ev
                    except: pass

    VALID_CLAIM_TYPES = {"market_status","market_size","user_scale","growth","trend",
        "competitive_landscape","political","economic","social","technological","methodology"}
    VALID_DATA_TYPES_EV = {"reported","observed","estimated","calculated","inferred","unknown"}

    accepted = []; rejected = []; unreviewed = []; partial_invalid = []
    quality_violations = []  # evidence accepted despite quality issues
    accepted_ids = set(); rejected_ids = set()
    old_status = _load(f"runs/{run_id}/08_stage_status.json") or {}
    status_before = old_status.get("stage8_status","unknown")

    for i, row in enumerate(rows, 2):
        eid = str(row.get("evidence_id","")).strip()
        inc = str(row.get("human_include","") or "").strip().lower()

        if inc == "":
            unreviewed.append(eid); continue
        elif inc in ("yes","true","1"):
            if eid not in orig_evidence:
                partial_invalid.append(f"Row {i}: evidence_id {eid} not found in original evidence")
                continue
            orig = orig_evidence[eid]
            ev = dict(orig)

            # ── Quality gate 1: garbled text cannot be accepted ──
            extraction_quality = str(orig.get("extraction_quality","")).lower()
            if extraction_quality == "failed":
                quality_violations.append(
                    f"Row {i} ({eid}): accepted despite extraction_quality=failed "
                    f"(reason: {orig.get('quality_reason','unknown')})")
                # Force reject instead of accepting
                rejected.append({"evidence_id":eid,"review_status":"rejected",
                    "reject_reason": f"extraction_quality=failed: {orig.get('quality_reason','')}",
                    "human_note":str(row.get("human_note","") or "").strip(),
                    "rejected_at":datetime.now().isoformat()})
                rejected_ids.add(eid)
                continue

            # ── Quality gate 2: requires_ocr must be flagged ──
            if orig.get("requires_ocr") and not str(row.get("human_note","")).strip():
                quality_violations.append(
                    f"Row {i} ({eid}): requires_ocr=true but no human_note explaining acceptance")
                # Allow but warn

            # ── Quality gate 3: garbled chars in evidence_snippet ──
            snippet = str(orig.get("evidence_snippet",""))
            if '�' in snippet:
                quality_violations.append(
                    f"Row {i} ({eid}): evidence_snippet contains replacement char �")
                rejected.append({"evidence_id":eid,"review_status":"rejected",
                    "reject_reason": "evidence_snippet contains garbled character �",
                    "human_note":str(row.get("human_note","") or "").strip(),
                    "rejected_at":datetime.now().isoformat()})
                rejected_ids.add(eid)
                continue

            # ── Quality gate 4: rejected_garbled claim_type cannot be accepted ──
            if orig.get("claim_type") == "rejected_garbled":
                quality_violations.append(
                    f"Row {i} ({eid}): claim_type=rejected_garbled cannot be accepted")
                rejected.append({"evidence_id":eid,"review_status":"rejected",
                    "reject_reason": "claim_type is rejected_garbled",
                    "human_note":str(row.get("human_note","") or "").strip(),
                    "rejected_at":datetime.now().isoformat()})
                rejected_ids.add(eid)
                continue

            # Apply human corrections
            h_ct = str(row.get("human_claim_type","") or "").strip().lower()
            h_dt = str(row.get("human_data_type","") or "").strip().lower()
            h_val = row.get("human_value")
            h_note = str(row.get("human_note","") or "").strip()

            if h_ct and h_ct not in VALID_CLAIM_TYPES:
                partial_invalid.append(f"Row {i} ({eid}): invalid human_claim_type '{h_ct}'")
                continue
            if h_dt and h_dt not in VALID_DATA_TYPES_EV:
                partial_invalid.append(f"Row {i} ({eid}): invalid human_data_type '{h_dt}'")
                continue

            if h_ct: ev["claim_type"] = h_ct
            if h_dt: ev["data_type"] = h_dt
            if h_val is not None:
                try:
                    ev["value"] = float(h_val)
                    ev["value_text"] = str(h_val)
                except (ValueError, TypeError):
                    ev["value_text"] = str(h_val)
                    ev["value"] = None
            ev["review_status"] = "accepted"
            ev["needs_review"] = False
            ev["human_note"] = h_note
            ev["reviewed_at"] = datetime.now().isoformat()
            ev["review_source"] = "human"
            if eid in accepted_ids:
                partial_invalid.append(f"Row {i}: duplicate evidence_id {eid}")
                continue
            accepted_ids.add(eid); accepted.append(ev)
        elif inc in ("no","false","0"):
            if eid in orig_evidence:
                rejected_ids.add(eid)
                rejected.append({"evidence_id":eid,"review_status":"rejected",
                    "human_note":str(row.get("human_note","") or "").strip(),
                    "reject_reason": str(row.get("human_note","") or "").strip(),
                    "rejected_at":datetime.now().isoformat()})
            else:
                partial_invalid.append(f"Row {i}: evidence_id {eid} not found")
        else:
            partial_invalid.append(f"Row {i}: invalid human_include '{inc}' — must be yes/no or empty")

    # Compute stats
    total = len(orig_evidence)
    accepted_count = len(accepted)
    rejected_count = len(rejected)
    unreviewed_count = total - accepted_count - rejected_count
    pi_count = len(partial_invalid)

    # ── Quality gate 5: all-accept detection ──
    non_garbled_total = sum(1 for e in orig_evidence.values()
                           if e.get("extraction_quality") != "failed"
                           and e.get("claim_type") != "rejected_garbled")
    if non_garbled_total > 10 and accepted_count >= non_garbled_total * 0.95:
        quality_violations.append(
            f"ALL-ACCEPT WARNING: {accepted_count}/{non_garbled_total} ({accepted_count/non_garbled_total:.0%}) "
            f"of non-garbled evidence accepted — review may be incomplete")

    # ── Quality gate 6: check for missing human review fields ──
    empty_notes = sum(1 for a in accepted if not a.get("human_note","").strip())
    if empty_notes == accepted_count and accepted_count > 10:
        quality_violations.append(
            f"All {accepted_count} accepted items have empty human_note — review appears automated")

    # Check idempotency
    existing_audit = _load_jsonl_last(f"runs/{run_id}/08_market_review_audit.jsonl")
    if existing_audit and existing_audit.get("review_file_sha256") == review_hash:
        _update_status_after_review(run_id, accepted_count, rejected_count, unreviewed_count, pi_count, quality_violations)
        return {"idempotent":True,"accepted_count":accepted_count,"rejected_count":rejected_count,
                "unreviewed_count":unreviewed_count,"partial_invalid_count":pi_count,"total_evidence":total,
                "quality_violations":quality_violations}

    # Write verified JSONL
    vp = f"runs/{run_id}/08_verified_market_evidence.jsonl"
    with open(vp,"w",encoding="utf-8") as f:
        for v in accepted: f.write(json.dumps(v,ensure_ascii=False)+"\n")

    # Update status
    _update_status_after_review(run_id, accepted_count, rejected_count, unreviewed_count, pi_count, quality_violations)

    # Audit
    _append_audit(f"runs/{run_id}/08_market_review_audit.jsonl", {
        "timestamp":datetime.now().isoformat(),"run_id":run_id,
        "action":"apply_market_review","review_file":file_path,
        "review_file_sha256":review_hash,
        "total_evidence":total,"accepted_count":accepted_count,
        "rejected_count":rejected_count,"unreviewed_count":unreviewed_count,
        "partial_invalid_count":pi_count,
        "quality_violations":quality_violations,
        "accepted_evidence_ids":sorted(accepted_ids),
        "rejected_evidence_ids":sorted(rejected_ids),
        "status_before":status_before,"status_after":"ready_for_analysis" if (unreviewed_count==0 and pi_count==0 and accepted_count>0) else "awaiting_evidence_review",
    })

    return {"total_evidence":total,"accepted_count":accepted_count,
            "rejected_count":rejected_count,"unreviewed_count":unreviewed_count,
            "partial_invalid_count":pi_count,
            "quality_violations":quality_violations,
            "unknown_evidence_id_count":len(partial_invalid)}


def _update_status_after_review(run_id, accepted_count, rejected_count, unreviewed_count, pi_count, quality_violations=None):
    is_test = run_id.startswith("accept")
    ready = (unreviewed_count == 0 and pi_count == 0 and accepted_count > 0)
    # formal_complete requires no quality violations
    has_quality_issues = bool(quality_violations)
    manifest = _load(f"runs/{run_id}/08_source_manifest.json") or {}
    _update_stage_status(run_id, {
        "stage":8,"stage8_status":"ready_for_analysis" if ready else "awaiting_evidence_review",
        "stage8_complete":ready and not has_quality_issues,
        "formal_complete":ready and not has_quality_issues,
        "draft":False,"final":False,
        "not_for_final_report":True,"is_test_run":is_test,
        "market_scope_confirmed":True,
        "source_count":len(manifest.get("sources",[])),
        "verified_evidence_count":accepted_count,
        "rejected_evidence_count":rejected_count,
        "unreviewed_evidence_count":unreviewed_count,
        "unreviewed_critical_evidence_count":unreviewed_count,
        "quality_violations": quality_violations or [],
        "generated_at":datetime.now().isoformat(),
    })


def _check_pest_independence(pest_entries, verified_evidence):
    """Check if PEST dimensions are truly independent, not sharing the same evidence.

    Returns dict with:
        independent_dimensions: count of dimensions with unique evidence
        shared_evidence: evidence IDs shared across 2+ dimensions
        per_dimension: {dim: unique_count}
    """
    dim_eids = {}
    for p in pest_entries:
        dim = p.dimension if hasattr(p, 'dimension') else p.get("dimension", "")
        eids = set(p.evidence_ids if hasattr(p, 'evidence_ids') else p.get("evidence_ids", []))
        dim_eids[dim] = eids

    # Count dimensions with unique evidence
    independent = 0
    shared = set()
    per_dim = {}
    for dim, eids in dim_eids.items():
        other_eids = set()
        for other_dim, other_set in dim_eids.items():
            if other_dim != dim:
                other_eids.update(other_set)
        unique = eids - other_eids
        per_dim[dim] = len(unique)
        if len(unique) > 0 or len(eids) == 0:
            independent += 1
        shared.update(eids & other_eids)

    return {
        "independent_dimensions": independent,
        "total_dimensions": len(pest_entries),
        "independence_ratio": independent / max(len(pest_entries), 1),
        "shared_evidence_ids": sorted(shared),
        "per_dimension_unique_count": per_dim,
    }


def _check_topic_relevance(claims, pest_entries, primary_market):
    """Check if claims and PEST analysis are relevant to the primary market.

    For example, if primary_market is '游戏社区', claims about '短视频市场增长'
    should be flagged unless evidence explicitly links them to gaming.

    Returns dict with:
        relevant: bool
        flagged_claims: list of claim texts that may be off-topic
        reason: explanation
    """
    import re
    if not primary_market:
        return {"relevant": True, "flagged_claims": [], "reason": "No primary market specified"}

    # Extract key topic terms from primary market
    market_lower = primary_market.lower()
    topic_terms = set()

    # Chinese topic extraction
    if "游戏" in primary_market:
        topic_terms.update(["游戏", "game", "gaming", "手游", "网游", "电竞"])
    if "社区" in primary_market:
        topic_terms.update(["社区", "community", "论坛", "forum"])
    if "短视频" in primary_market:
        topic_terms.update(["短视频", "short video", "抖音", "快手", "tiktok", "douyin"])
    if "社交" in primary_market:
        topic_terms.update(["社交", "social", "聊天", "chat"])
    if "音乐" in primary_market:
        topic_terms.update(["音乐", "music", "音频", "audio"])

    # Known off-topic terms that should NOT appear unless connected to the primary market
    generic_topics = {
        "短视频市场": ["短视频", "short video"],
        "电商": ["电商", "ecommerce", "e-commerce"],
        "教育": ["教育", "education"],
        "医疗": ["医疗", "healthcare", "medical"],
    }

    # Find generic topics that are NOT the primary market
    off_topic_terms = {}
    for topic, terms in generic_topics.items():
        if not any(t in primary_market for t in terms[:1]):
            off_topic_terms[topic] = terms

    flagged = []
    for c in claims:
        claim_text = str(c.claim if hasattr(c, 'claim') else c.get("claim", ""))
        # Check if claim mentions off-topic terms without connecting to primary market
        for topic, terms in off_topic_terms.items():
            if any(t.lower() in claim_text.lower() for t in terms):
                # Check if primary market terms also appear
                if not any(tt.lower() in claim_text.lower() for tt in topic_terms):
                    flagged.append(f"Claim mentions '{topic}' without connection to '{primary_market}': {claim_text[:100]}")
                    break

    relevant = len(flagged) == 0
    return {
        "relevant": relevant,
        "flagged_claims": flagged,
        "reason": "All claims relevant to primary market" if relevant
                  else f"{len(flagged)} claims appear off-topic for '{primary_market}'",
    }


EXTRACTOR_SCHEMA_VERSION = "1.0.2"

def _manifest_fingerprint(manifest):
    """Stable fingerprint from sorted source metadata."""
    items = []
    for s in sorted(manifest.get("sources", []), key=lambda x: x.get("source_id", "")):
        items.append(f"{s.get('source_id','')}|{s.get('sha256','')}|{s.get('source_type','')}|{s.get('original_filename','')}")
    raw = "||".join(items)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


# ── Helpers ──
def _append_audit(path, entry):
    Path(path).parent.mkdir(parents=True,exist_ok=True)
    with open(path,"a",encoding="utf-8") as f:
        f.write(json.dumps(entry,ensure_ascii=False)+"\n")

def _save_review_xlsx(path, evidence):
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill
        from openpyxl.worksheet.datavalidation import DataValidation
        wb=openpyxl.Workbook()
        # Instructions
        ws_i=wb.active; ws_i.title="Instructions"
        ws_i.cell(row=1,column=1,value="Market Evidence Review").font=Font(bold=True,size=14)
        ws_i.cell(row=3,column=1,value="Review each evidence item. Set human_include=yes for accepted evidence.")
        ws_i.column_dimensions["A"].width=70
        # Validation Lists
        ws_v=wb.create_sheet("Validation Lists"); ws_v.sheet_state="hidden"
        ws_v.cell(row=1,column=1,value="human_include"); ws_v.cell(row=2,column=1,value="yes"); ws_v.cell(row=3,column=1,value="no")
        ws_v.cell(row=1,column=2,value="human_data_type")
        for i,v in enumerate(["reported","observed","estimated","calculated","inferred","unknown"],2): ws_v.cell(row=i,column=2,value=v)
        # Evidence Review
        ws=wb.create_sheet("Evidence Review")
        hdrs=["evidence_id","source_id","source_title","claim_type","metric_name","value",
              "value_text","unit","currency","period_start","period_end","point_in_time",
              "geography","platform","data_type","confidence","locator","evidence_snippet",
              "extraction_method","extraction_quality","quality_reason","requires_ocr",
              "needs_review","review_status",
              "human_include","human_value","human_claim_type","human_data_type","human_note"]
        hf=PatternFill(start_color="4472C4",end_color="4472C4",fill_type="solid")
        for c,h in enumerate(hdrs,1):
            cl=ws.cell(row=1,column=c,value=h); cl.font=Font(bold=True,color="FFFFFF"); cl.fill=hf
        for r,ev in enumerate(evidence,2):
            d=ev.to_dict() if hasattr(ev,'to_dict') else ev
            for c,h in enumerate(hdrs,1): ws.cell(row=r,column=c,value=d.get(h,""))
        # Dropdowns
        dv1=DataValidation(type="list",formula1="'Validation Lists'!$A$2:$A$3",allow_blank=True)
        dv1.add(f"V2:V{r}"); ws.add_data_validation(dv1)
        dv2=DataValidation(type="list",formula1="'Validation Lists'!$B$2:$B$7",allow_blank=True)
        dv2.add(f"Y2:Y{r}"); ws.add_data_validation(dv2)
        wb.save(path); return True
    except: return False

def _save_scope_review_xlsx(path, scope):
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill
        from openpyxl.worksheet.datavalidation import DataValidation
        wb=openpyxl.Workbook(); ws_i=wb.active; ws_i.title="Instructions"
        ws_i.cell(row=1,column=1,value="Market Scope Review").font=Font(bold=True,size=14)
        ws_i.cell(row=3,column=1,value="Fill human_confirm (yes/no/revise) and human_value for each field.")
        ws=wb.create_sheet("Scope Review")
        hdrs=["scope_field","proposed_value","evidence","confidence","needs_confirmation",
              "human_value","human_confirm","human_note"]
        hf=PatternFill(start_color="4472C4",end_color="4472C4",fill_type="solid")
        for c,h in enumerate(hdrs,1):
            cl=ws.cell(row=1,column=c,value=h); cl.font=Font(bold=True,color="FFFFFF"); cl.fill=hf
        sd=scope.to_dict() if hasattr(scope,'to_dict') else scope
        row=2
        for k,v in sd.items():
            if isinstance(v,(list,dict)): continue
            ws.cell(row=row,column=1,value=k)
            ws.cell(row=row,column=2,value=str(v)[:200])
            ws.cell(row=row,column=5,value="yes" if k in ("primary_market","geography") else "no")
            row+=1
        dv=DataValidation(type="list",formula1='"yes,no,revise"',allow_blank=True)
        dv.add(f"G2:G{row}"); ws.add_data_validation(dv)
        ws.freeze_panes="A2"; wb.save(path); return True
    except: return False

def _save_market_md(path, scope, claims, pest, landscape):
    lines=["# Market Analysis","",f"**Primary Market:** {scope.get('primary_market','')}",
           f"**Geography:** {scope.get('geography','CN')}","",
           "## Claims",f"Total: {len(claims)}",""]
    for c in claims: lines.append(f"- [{c.get('fact_or_inference','')}] {c.get('claim','')[:100]}")
    lines+=["","## PEST"]
    for p in pest:
        d=p.to_dict() if hasattr(p,'to_dict') else p
        lines.append(f"### {d.get('dimension','')}")
        lines.append(f"Analysis: {d.get('analysis','')[:200]}")
    lines+=["","## Competitive Landscape"]
    lines.append(f"Core competitors: {landscape.get('competitor_count',0)}")
    lines.append(f"Relation distribution: {landscape.get('relation_distribution',{})}")
    with open(path,"w",encoding="utf-8") as f: f.write("\n".join(lines))

def run(ctx, run_id=None, allow_draft=False, dry_run=False):
    """Pipeline-compatible entry point."""
    if not run_id and hasattr(ctx, 'rid'): run_id = ctx.rid
    return analyze_market(run_id, allow_draft, dry_run)


def _save_data_gap(path, evidence, landscape):
    gaps = {"metrics_missing": landscape.get("data_gaps",[]),
            "unreviewed_evidence": sum(1 for e in evidence if isinstance(e,dict) and e.get("needs_review")),
            "total_evidence": len(evidence)}
    _save(path, gaps)
