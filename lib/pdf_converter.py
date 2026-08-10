"""
Unified DOCX→PDF converter — single entry point for ALL call sites.

Every DOCX→PDF operation in the project MUST use convert_docx_to_pdf() from
this module. No other code may construct its own LibreOffice command line.

Key invariants:
- Windows: prefers C:\\Program Files\\LibreOffice\\program\\soffice.com
- Every conversion uses a unique temp output directory
- Every conversion uses a unique LibreOffice UserInstallation (no lock conflicts)
- Default timeout 180s, configurable via STAGE10_PDF_TIMEOUT env var
- Subprocess properly terminated on timeout (including child processes)
- Temp directories cleaned up even on failure
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Optional


def _get_libreoffice_path() -> Optional[str]:
    """Find LibreOffice executable. Windows: prefer soffice.com over soffice.exe."""
    candidates = []
    if os.name == 'nt':
        candidates = [
            "C:\\Program Files\\LibreOffice\\program\\soffice.com",
            "C:\\Program Files\\LibreOffice\\program\\soffice.exe",
            "C:\\Program Files (x86)\\LibreOffice\\program\\soffice.com",
            "C:\\Program Files (x86)\\LibreOffice\\program\\soffice.exe",
        ]
    candidates += [
        "soffice",
        "libreoffice",
        "/usr/bin/soffice",
        "/usr/bin/libreoffice",
    ]
    for lp in candidates:
        try:
            result = subprocess.run(
                [lp, "--version"], capture_output=True, timeout=15,
            )
            if result.returncode == 0:
                return lp
        except (FileNotFoundError, subprocess.TimeoutExpired):
            continue
    return None


def _get_timeout() -> int:
    """Get PDF conversion timeout in seconds. Default 180s."""
    try:
        return int(os.environ.get("STAGE10_PDF_TIMEOUT", "180"))
    except ValueError:
        return 180


def _terminate_process_tree(proc: subprocess.Popen) -> None:
    """Terminate a process and all its children. Does NOT affect other processes."""
    import signal
    try:
        if os.name == 'nt':
            # Windows: terminate the process tree
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True, timeout=10,
            )
        else:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
    except Exception:
        # Best-effort cleanup
        try:
            proc.kill()
        except Exception:
            pass


def _safe_rmtree(path: str) -> None:
    """Safely remove a directory tree, ignoring errors."""
    try:
        if os.path.exists(path):
            shutil.rmtree(path, ignore_errors=True)
    except Exception:
        pass


def convert_docx_to_pdf(
    docx_path: str,
    output_pdf_path: str,
    libreoffice_path: Optional[str] = None,
) -> dict:
    """Convert a DOCX file to PDF via LibreOffice with full isolation.

    This is the SINGLE entry point for all DOCX→PDF conversion in the project.
    All call sites (generate-report, validate_stage10_content.py, integration
    tests) MUST use this function.

    Args:
        docx_path: Absolute path to the source .docx file.
        output_pdf_path: Absolute path where the final PDF should be placed.
        libreoffice_path: Optional LibreOffice path (auto-detected if None).

    Returns:
        dict with keys:
            success: bool
            exit_code: int or None
            stdout: str
            stderr: str
            duration_seconds: float
            source_docx: str
            output_pdf: str
            pdf_sha256: str or None
            docx_sha256: str
            pdf_pages: int
            validation_issues: list[str]
            error: str or None
            converter: str
            converter_version: str
            profile_path: str (temp UserInstallation)
            timeout_seconds: int
    """
    timeout = _get_timeout()
    result = {
        "success": False,
        "exit_code": None,
        "stdout": "",
        "stderr": "",
        "duration_seconds": 0.0,
        "source_docx": os.path.abspath(docx_path),
        "output_pdf": os.path.abspath(output_pdf_path),
        "pdf_sha256": None,
        "docx_sha256": "",
        "pdf_pages": 0,
        "validation_issues": [],
        "error": None,
        "converter": "LibreOffice",
        "converter_version": "",
        "profile_path": "",
        "timeout_seconds": timeout,
        "generated_at": datetime.now().isoformat(),
    }

    # Check source exists
    if not os.path.exists(docx_path):
        result["error"] = f"DOCX not found: {docx_path}"
        return result

    # Compute DOCX hash early
    try:
        result["docx_sha256"] = hashlib.sha256(
            open(docx_path, "rb").read()
        ).hexdigest()
    except Exception:
        result["docx_sha256"] = ""

    # Find LibreOffice
    lo_path = libreoffice_path or _get_libreoffice_path()
    if not lo_path:
        result["error"] = (
            "LibreOffice not found. Install LibreOffice or set "
            "STAGE10_LIBREOFFICE_PATH environment variable."
        )
        return result

    result["converter"] = lo_path

    # Get LibreOffice version
    try:
        ver_result = subprocess.run(
            [lo_path, "--version"], capture_output=True, timeout=15,
        )
        if ver_result.returncode == 0:
            result["converter_version"] = ver_result.stdout.decode(
                "utf-8", errors="replace"
            ).strip()
    except Exception:
        pass

    # Create unique temp output directory
    temp_outdir = tempfile.mkdtemp(prefix="s10_pdf_out_")

    # Create unique LibreOffice UserInstallation directory
    temp_profile = tempfile.mkdtemp(prefix="s10_lo_profile_")
    result["profile_path"] = temp_profile

    # Build the command with full isolation flags
    docx_abs = os.path.abspath(docx_path)
    profile_uri = f"file:///{temp_profile.replace(os.sep, '/')}"
    cmd = [
        lo_path,
        f"-env:UserInstallation={profile_uri}",
        "--headless",
        "--nologo",
        "--nodefault",
        "--nolockcheck",
        "--nofirststartwizard",
        "--convert-to", "pdf:writer_pdf_Export",
        "--outdir", temp_outdir,
        docx_abs,
    ]

    proc = None
    try:
        t0 = time.time()
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            stdout_bytes, stderr_bytes = proc.communicate(timeout=timeout)
            elapsed = time.time() - t0

            result["exit_code"] = proc.returncode
            result["stdout"] = stdout_bytes.decode("utf-8", errors="replace")
            result["stderr"] = stderr_bytes.decode("utf-8", errors="replace")
            result["duration_seconds"] = round(elapsed, 2)

        except subprocess.TimeoutExpired:
            elapsed = time.time() - t0
            # Terminate ONLY this process tree — not user's LibreOffice
            _terminate_process_tree(proc)
            result["error"] = (
                f"LibreOffice conversion timed out after {timeout}s "
                f"(elapsed={elapsed:.1f}s)"
            )
            result["duration_seconds"] = round(elapsed, 2)
            result["exit_code"] = -1
            _safe_rmtree(temp_outdir)
            _safe_rmtree(temp_profile)
            return result

    except Exception as e:
        result["error"] = f"LibreOffice conversion error: {type(e).__name__}: {e}"
        _safe_rmtree(temp_outdir)
        _safe_rmtree(temp_profile)
        return result

    # ── Find generated PDF ──
    temp_pdfs = list(Path(temp_outdir).glob("*.pdf"))
    if not temp_pdfs:
        result["error"] = (
            f"No PDF produced by LibreOffice. "
            f"stdout: {result['stdout'][:200]}, "
            f"stderr: {result['stderr'][:200]}"
        )
        _safe_rmtree(temp_outdir)
        _safe_rmtree(temp_profile)
        return result

    temp_pdf_path = str(temp_pdfs[0])

    # ── Compute PDF hash ──
    try:
        result["pdf_sha256"] = hashlib.sha256(
            open(temp_pdf_path, "rb").read()
        ).hexdigest()
    except Exception:
        result["pdf_sha256"] = ""

    # ── Page count ──
    result["pdf_pages"] = _pdf_page_count(temp_pdf_path)

    # ── Validate temp PDF ──
    is_valid, issues = _validate_temp_pdf(temp_pdf_path)
    result["validation_issues"] = issues

    if not is_valid:
        result["error"] = (
            f"Generated PDF failed content validation: {'; '.join(issues)}"
        )
        # Keep temp PDF for debugging
        result["output_pdf"] = temp_pdf_path
        _safe_rmtree(temp_profile)
        return result

    # ── Atomic replace: move temp PDF to official location ──
    try:
        os.makedirs(os.path.dirname(output_pdf_path), exist_ok=True)
        try:
            os.replace(temp_pdf_path, output_pdf_path)
        except OSError:
            shutil.copy2(temp_pdf_path, output_pdf_path)
            os.unlink(temp_pdf_path)
    except Exception as e:
        result["error"] = f"Failed to atomically replace PDF: {e}"
        result["output_pdf"] = temp_pdf_path
        _safe_rmtree(temp_profile)
        return result

    result["success"] = True
    result["output_pdf"] = os.path.abspath(output_pdf_path)

    # ── Cleanup ──
    _safe_rmtree(temp_outdir)
    _safe_rmtree(temp_profile)

    return result


def _pdf_page_count(pdf_path: str) -> int:
    """Count pages in a PDF file. Returns -1 on failure."""
    try:
        from pypdf import PdfReader
        reader = PdfReader(pdf_path)
        return len(reader.pages)
    except Exception:
        try:
            from PyPDF2 import PdfReader as PdfReader2
            reader = PdfReader2(pdf_path)
            return len(reader.pages)
        except Exception:
            return -1


def _validate_temp_pdf(pdf_path: str) -> tuple:
    """Validate a temporary PDF before atomically replacing the official one.

    Returns (is_valid, list_of_issues).
    """
    issues = []

    if not os.path.exists(pdf_path):
        issues.append("PDF file does not exist")
        return False, issues

    size = os.path.getsize(pdf_path)
    if size <= 0:
        issues.append(f"PDF file size is {size}")
        return False, issues

    pages = _pdf_page_count(pdf_path)
    if pages < 0:
        issues.append("PDF cannot be read by pypdf/PyPDF2")
        return False, issues
    if pages <= 0:
        issues.append(f"PDF has {pages} pages")
        return False, issues

    return len(issues) == 0, issues
