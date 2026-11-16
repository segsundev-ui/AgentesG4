# -*- coding: utf-8 -*-
"""
store.py — Estado persistido do painel local de Estudo de Mercado (schema market-panel/v1).

Responsabilidades:
- Persistência em ``<data-dir>/state.json`` com lock de arquivo ENTRE PROCESSOS
  (msvcrt no Windows, fcntl em POSIX) e substituição atômica (tempfile + os.replace).
- Validação estrita de entradas do gestor (HTTP) e das entradas consolidadas do assistente (CLI).
- Recálculo real: executa ``calculate.py`` por subprocesso (``sys.executable -B``, sem shell)
  em diretório de scratch configurável; falha do CLI ou do hash do motor nunca gera resultado.
- Fila de solicitações de pesquisa (queued → running → completed/stale/error) com snapshot
  privado; o prompt contém apenas ID e caminho relativo do projeto (nunca custos/margens).

Somente biblioteca padrão. Nenhuma escrita em ERP, nenhuma rede.
"""

from __future__ import annotations

import ast
import copy
import hashlib
import json
import math
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

PANEL_DIR = Path(__file__).resolve().parent
PROJECT_DIR = PANEL_DIR.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import calculate  # noqa: E402  (somente helpers read-only: _sanitize, _redact_url, _has_timezone)

SCHEMA = "market-panel/v1"
CALC_SCHEMA = calculate.SCHEMA
KNOWN_CHANNELS = tuple(calculate.KNOWN_CHANNELS)
CALC_PATH = PROJECT_DIR / "calculate.py"
STUDY_PATH = PROJECT_DIR / "engine" / "study_experimental.py"
PRICING_PATH = PROJECT_DIR / "engine" / "pricing_spreadsheet.py"
ENGINE_PATH = PROJECT_DIR / "engine" / "motor_original.py"
MANIFEST_PATH = PROJECT_DIR / "engine" / "manifest.json"
DEFAULT_DATA_DIR = PANEL_DIR / "data"
DEFAULT_SCRATCH_DIR = Path(tempfile.gettempdir()) / "estudo-de-mercado-panel-scratch"
PROJECT_REL = "projects/estudo-de-mercado"

MANAGER_COST_SOURCE = "Informado pelo gestor no painel"
SEED_LABEL = "Piloto histórico"
REVIEW_DECISIONS = ("continuar_avaliacao", "solicitar_revisao", "nao_avancar")
REQUEST_STATUSES = ("queued", "running", "completed", "stale", "error")
ACTIVE_REQUEST_STATUSES = ("queued", "running")

MAX_ITEMS_TOTAL = 1000
MAX_BATCH_ITEMS = 50
MAX_OFFERS_PER_ITEM = 60
MAX_TITLE = 300
MAX_SKU = 64
MAX_SPECS = 4000
MAX_SOURCE = 300
MAX_INSTRUCTIONS = 2000
MAX_COMMENT = 2000
MAX_COST = 10_000_000.0
MAX_WEIGHT = 1000.0
MAX_UNITS = 10_000
MAX_FILE_BYTES = 10 * 1024 * 1024
HISTORY_VISIBLE = 20
LOCK_TIMEOUT = 30.0
CALC_TIMEOUT = 120
COMPLETING_STALE_AFTER = timedelta(minutes=15)

ID_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,78}[a-z0-9])?$")
REQ_ID_RE = re.compile(r"^req-[0-9]{14}-[0-9a-f]{6}$")
_CTRL_STRICT = re.compile(r"[\x00-\x1f\x7f]")
_CTRL_TEXT = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

INPUT_EDITABLE = ("sku", "title", "cost", "units_per_pack", "weight_kg", "weight_source", "specifications", "study", "pricing")
INPUT_SERVER_ONLY = ("input_id", "cost_source", "cost_recorded_at")
FORBIDDEN_FROM_BROWSER = ("offers", "olist", "result", "review", "history", "analysis_input",
                          "result_revision", "result_generation", "recommended_price",
                          "approval_ready", "write_enabled", "economics_validated")
IDENTITY_KEYS = ("sku", "title", "specifications", "units_per_pack")


class PanelError(Exception):
    """Erro com status HTTP e mensagem clara, segura para exibir (sem dados brutos)."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class CalcError(PanelError):
    def __init__(self, message: str):
        super().__init__(500, message)


# ---------------------------------------------------------------------------
# JSON estrito / utilitários
# ---------------------------------------------------------------------------

def _reject_constant(name):
    raise ValueError(f"constante JSON não permitida: {name}")


def _unique_pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("chave JSON duplicada")
        out[key] = value
    return out


def strict_loads(text: str):
    """JSON estrito: sem NaN/Infinity e sem chaves duplicadas."""
    return json.loads(text, parse_constant=_reject_constant, object_pairs_hook=_unique_pairs)


def strict_dumps(obj, indent=None) -> str:
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=indent)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


CODE_META_KEYS = ("calculate_sha256", "calculate_version", "study_sha256", "study_version", "pricing_sha256", "pricing_version")


def _code_snapshot(calc_path=CALC_PATH):
    """Read code identity without importing it; metadata is provenance, not approval.

    File signatures also detect a changed-and-restored file during execution. This
    is a local change guard, not an adversarial filesystem attestation.
    """
    out = {}
    for prefix, path, version_key in (("calculate", Path(calc_path), "SCHEMA"),
                                      ("study", STUDY_PATH, "VERSION"),
                                      ("pricing", PRICING_PATH, "VERSION")):
        before = path.stat()
        raw = path.read_bytes()
        after = path.stat()
        signature = lambda st: (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        if signature(before) != signature(after):
            raise CalcError("Código alterado durante inspeção; recalcule com código estável")
        version = None
        for node in ast.parse(raw.decode("utf-8-sig")).body:
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == version_key for t in node.targets):
                try:
                    version = ast.literal_eval(node.value)
                except (ValueError, TypeError):
                    pass
        out[prefix + "_sha256"] = _sha256_bytes(raw)
        out[prefix + "_version"] = version if isinstance(version, str) and version else None
        out[prefix + "_signature"] = signature(after)
    return out


def _require_unchanged_code(snapshot, calc_path=CALC_PATH):
    try:
        unchanged = _code_snapshot(calc_path) == snapshot
    except (OSError, ValueError, SyntaxError, UnicodeError):
        unchanged = False
    if not unchanged:
        raise PanelError(409, "Código do cálculo alterado durante execução/commit; nada incorporado, recalcule")


def _code_meta(out):
    return {key: out["code_snapshot"][key] for key in CODE_META_KEYS}


def _composition_identity(study):
    # Sorted multiset: duplicates retain multiplicity; component order is not identity.
    rows = [{key: c.get(key) for key in ("sku", "title", "quantity")}
            for c in ((study or {}).get("components") or [])]
    return sorted(strict_dumps(row, indent=None) for row in rows)


def _study_sha256(study):
    normalized = copy.deepcopy(study)
    if isinstance(normalized, dict) and isinstance(normalized.get("components"), list):
        normalized["components"] = sorted(normalized["components"],
            key=lambda row: json.dumps(row, sort_keys=True, ensure_ascii=False, allow_nan=False))
    return _sha256_bytes(json.dumps(normalized, sort_keys=True, ensure_ascii=False,
                                  allow_nan=False).encode("utf-8"))


def _pricing_sha256(pricing):
    normalized = copy.deepcopy(pricing)
    if isinstance(normalized, dict) and isinstance(normalized.get("disabled_rates"), list):
        normalized["disabled_rates"] = sorted(normalized["disabled_rates"])
    return _sha256_bytes(json.dumps(normalized, sort_keys=True, ensure_ascii=False,
                                  allow_nan=False).encode("utf-8"))


def _locks_valid(res):
    return (isinstance(res, dict) and "recommended_price" in res and res["recommended_price"] is None
            and all(res.get(key) is False for key in ("approval_ready", "write_enabled", "economics_validated")))


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _parse_iso(value):
    if not isinstance(value, str) or not calculate._has_timezone(value):
        return None
    return datetime.fromisoformat(value)


def system_now() -> datetime:
    dt = datetime.now(timezone.utc).astimezone()
    if dt.tzinfo is None or dt.utcoffset() is None:  # pragma: no cover - defesa
        raise PanelError(500, "Relógio do sistema sem fuso horário verificável")
    return dt.replace(microsecond=0)


def _slug(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii")
    norm = re.sub(r"[^a-z0-9]+", "-", norm.lower()).strip("-")
    return norm[:40].strip("-") or "item"


def _str_field(d, key, maxlen, *, required=False, allow_none=True, multiline=False):
    if key not in d or d[key] is None:
        if required:
            raise PanelError(422, f"Campo obrigatório ausente: {key}")
        if not allow_none and key in d:
            raise PanelError(422, f"Campo {key} não pode ser nulo")
        return None
    v = d[key]
    if not isinstance(v, str):
        raise PanelError(422, f"Campo {key} deve ser texto")
    if len(v) > maxlen:
        raise PanelError(422, f"Campo {key} excede {maxlen} caracteres")
    if (_CTRL_TEXT if multiline else _CTRL_STRICT).search(v):
        raise PanelError(422, f"Campo {key} contém caracteres de controle")
    return v.strip()


def _expect_int(d, key):
    v = d.get(key)
    if not _is_int(v) or v < 0:
        raise PanelError(422, f"Campo {key} deve ser inteiro não negativo")
    return v


def _only_keys(d, allowed, where):
    extra = [k for k in d if k not in allowed]
    if extra:
        k = sorted(extra)[0]
        if k in FORBIDDEN_FROM_BROWSER:
            raise PanelError(422, f"Campo não aceito pelo painel: {k}")
        raise PanelError(422, f"Campo desconhecido em {where}: {k}")


# ---------------------------------------------------------------------------
# Lock entre processos
# ---------------------------------------------------------------------------

_THREAD_LOCKS: dict[str, threading.Lock] = {}
_THREAD_LOCKS_GUARD = threading.Lock()


def _thread_lock_for(path: Path) -> threading.Lock:
    key = os.path.normcase(str(path.resolve()))
    with _THREAD_LOCKS_GUARD:
        return _THREAD_LOCKS.setdefault(key, threading.Lock())


class InterProcessLock:
    """Lock exclusivo por arquivo, válido entre processos (msvcrt/fcntl) e threads."""

    def __init__(self, path: Path, timeout: float = LOCK_TIMEOUT):
        self.path = Path(path)
        self.timeout = timeout

    @contextmanager
    def hold(self):
        tlock = _thread_lock_for(self.path)
        if not tlock.acquire(timeout=self.timeout):
            raise PanelError(503, "Estado ocupado; tente novamente em instantes")
        fd = None
        locked = False
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(str(self.path), os.O_RDWR | os.O_CREAT, 0o600)
            if os.fstat(fd).st_size == 0:
                os.write(fd, b"0")
            deadline = time.monotonic() + self.timeout
            while True:
                try:
                    self._lock(fd)
                    locked = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise PanelError(503, "Estado bloqueado por outro processo; tente novamente")
                    time.sleep(0.02)
            yield
        finally:
            try:
                if fd is not None:
                    if locked:
                        self._unlock(fd)
                    os.close(fd)
            finally:
                tlock.release()

    @staticmethod
    def _lock(fd):
        if os.name == "nt":
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    @staticmethod
    def _unlock(fd):
        if os.name == "nt":
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_UN)


# ---------------------------------------------------------------------------
# Motor / CLI de cálculo
# ---------------------------------------------------------------------------

def engine_status() -> dict:
    """Verifica o hash do motor contra o manifest (sem alterá-los)."""
    out = {"engine_version": None, "engine_sha256": None, "engine_expected_sha256": None,
           "engine_verified": False}
    try:
        manifest = strict_loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        out["engine_version"] = manifest.get("version")
        out["engine_expected_sha256"] = manifest.get("sha256")
        out["engine_sha256"] = _sha256_file(ENGINE_PATH)
        out["engine_verified"] = (isinstance(manifest.get("sha256"), str)
                                  and out["engine_sha256"] == manifest["sha256"])
    except (OSError, ValueError):
        out["engine_verified"] = False
    return out


def _check_result_item(res, sent, channel, study_version=None, pricing_version=None):
    if not isinstance(res, dict):
        raise CalcError("Saída do cálculo inválida (item não é objeto); nenhum resultado foi gravado")
    if res.get("input_id") != sent["input_id"]:
        raise CalcError("Saída do cálculo não corresponde aos itens enviados; nenhum resultado foi gravado")
    status = res.get("status")
    if status not in ("ok", "erro"):
        raise CalcError("Saída do cálculo com status desconhecido; nenhum resultado foi gravado")
    if status != "ok" and "study_economics" in res:
        study = res["study_economics"]
        expected = study_version or _code_snapshot()["study_version"]
        if not _locks_valid(study) or not expected or study.get("version") != expected:
            raise CalcError("Saída experimental sem versão/travas seguras; nada foi gravado")
    if status == "ok":
        same = (res.get("cost") == sent.get("cost") and res.get("units_per_pack") == sent.get("units_per_pack", 1)
                and res.get("channel") == channel and res.get("weight_kg") == sent.get("weight_kg"))
        locks = _locks_valid(res)
        study = res.get("study_economics")
        if study_version is None:
            study_version = _code_snapshot()["study_version"]
        if (not _locks_valid(study) or not study_version or study.get("version") != study_version):
            raise CalcError("Saída experimental sem versão/travas seguras; nada foi gravado")
        pricing = res.get("spreadsheet_pricing")
        pricing_version = pricing_version or _code_snapshot()["pricing_version"]
        if (not _locks_valid(pricing) or pricing.get("version") != pricing_version
                or pricing.get("channel") != channel or pricing.get("cost") != sent.get("cost")
                or pricing.get("status") not in ("ready", "pending", "not_configured")):
            raise CalcError("Saída da planilha sem versão/travas/custo/canal corretos; nada foi gravado")
        try:
            expected_pricing = calculate.pricing_engine.validate_pricing(sent.get("pricing"))
        except ValueError:
            raise CalcError("Configuração da planilha inválida no snapshot")
        if _pricing_sha256(pricing.get("parameters")) != _pricing_sha256(expected_pricing):
            raise CalcError("Parâmetros usados no cálculo da planilha divergem do snapshot")
        if not same:
            raise CalcError("Saída do cálculo diverge de custo/unidade/canal/peso enviados; nada foi gravado")
        if not locks:
            raise CalcError("Saída do cálculo violou travas (preço recomendado/aprovação/escrita); nada foi gravado")


def run_calc_cli(items: list, channel: str, reference_iso: str, scratch_dir: Path,
                 calc_path: Path = CALC_PATH) -> dict:
    """Executa o CLI real em diretório temporário isolado e devolve a saída validada.

    Retorna {"items": [...], "output_sha256": str, "input_sha256": str}.
    """
    if channel not in KNOWN_CHANNELS:
        raise CalcError("Canal inválido para cálculo")
    eng = engine_status()
    if not eng["engine_verified"]:
        raise CalcError("Hash do motor não confere com o manifest; cálculo bloqueado e nada foi gravado")
    if not Path(calc_path).is_file():
        raise CalcError("calculate.py não encontrado; cálculo bloqueado")
    try:
        code_snapshot = _code_snapshot(calc_path)
    except (OSError, ValueError, SyntaxError, UnicodeError):
        raise CalcError("Não foi possível inspecionar versão do código; cálculo bloqueado")
    scratch_dir = Path(scratch_dir)
    scratch_dir.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="calc-", dir=str(scratch_dir)))
    try:
        payload = {"channel": channel, "observed_at": reference_iso, "items": items}
        in_bytes = strict_dumps(payload, indent=2).encode("utf-8")
        in_path = work / "entrada.json"
        out_path = work / "resultado.json"
        in_path.write_bytes(in_bytes)
        # -B prevents writes, but alone still permits reading old project .pyc.
        # An isolated, empty cache prefix forces imports from the inspected sources.
        child_env = dict(os.environ, PYTHONPYCACHEPREFIX=str(work / "pycache"))
        kwargs = {"env": child_env}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.run(
                [sys.executable, "-B", str(calc_path), "--input", str(in_path), "--output", str(out_path)],
                cwd=str(work), shell=False, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, timeout=CALC_TIMEOUT, **kwargs)
        except subprocess.TimeoutExpired:
            raise CalcError("Cálculo local excedeu o tempo limite; nenhum resultado foi gravado")
        except OSError:
            raise CalcError("Não foi possível executar o cálculo local; nenhum resultado foi gravado")
        _require_unchanged_code(code_snapshot, calc_path)
        if proc.returncode != 0:
            raise CalcError(f"Cálculo local falhou (código {proc.returncode}); nenhum resultado foi gravado")
        try:
            out_bytes = out_path.read_bytes()
            data = strict_loads(out_bytes.decode("utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            raise CalcError("Saída do cálculo ausente ou inválida; nenhum resultado foi gravado")
        if not isinstance(data, dict) or data.get("schema") != CALC_SCHEMA:
            raise CalcError("Saída do cálculo com schema inesperado; nenhum resultado foi gravado")
        if (data.get("channel") != channel or data.get("observed_at") != reference_iso
                or data.get("approval_ready") is not False or data.get("write_enabled") is not False
                or data.get("economics_validated") is not False):
            raise CalcError("Saída do cálculo inconsistente com o lote; nenhum resultado foi gravado")
        res_items = data.get("items")
        if not isinstance(res_items, list) or len(res_items) != len(items):
            raise CalcError("Saída do cálculo com quantidade de itens divergente; nada foi gravado")
        for res, sent in zip(res_items, items):
            _check_result_item(res, sent, channel, code_snapshot["study_version"], code_snapshot["pricing_version"])
        _require_unchanged_code(code_snapshot, calc_path)
        return {"items": res_items, "output_sha256": _sha256_bytes(out_bytes),
                "input_sha256": _sha256_bytes(in_bytes), "engine_sha256": eng["engine_sha256"],
                "code_snapshot": code_snapshot}
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------

def _empty_state(now_iso: str) -> dict:
    return {"schema": SCHEMA, "revision": 0, "updated_at": now_iso, "items": [], "requests": []}


def _calc_title(inp: dict) -> str:
    return inp.get("title") or f"SKU {inp.get('sku')}"


def _norm_specs(v):
    return v if isinstance(v, str) else ""


class PanelStore:
    def __init__(self, data_dir=None, scratch_dir=None, clock=None, calc_path=None):
        self.data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
        self.scratch_dir = Path(scratch_dir) if scratch_dir else DEFAULT_SCRATCH_DIR
        self.state_path = self.data_dir / "state.json"
        self.lock = InterProcessLock(self.data_dir / "state.lock")
        self._clock = clock or system_now
        self.calc_path = Path(calc_path) if calc_path else CALC_PATH
        # Gancho de teste: chamado entre o cálculo (fora do lock) e o commit.
        self._between_phases_hook = None

    # ----- tempo -----
    def now(self) -> datetime:
        dt = self._clock()
        if not isinstance(dt, datetime) or dt.tzinfo is None or dt.utcoffset() is None:
            raise PanelError(500, "Relógio sem fuso horário verificável")
        return dt.replace(microsecond=0)

    def now_iso(self) -> str:
        return self.now().isoformat(timespec="seconds")

    # ----- persistência -----
    def _load_unlocked(self) -> dict:
        if not self.state_path.exists():
            return _empty_state(self.now_iso())
        try:
            raw = self.state_path.read_bytes()
            if len(raw) > 200 * 1024 * 1024:
                raise ValueError("arquivo grande demais")
            state = strict_loads(raw.decode("utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            raise PanelError(500, "Estado persistido ilegível; nada foi sobrescrito")
        if (not isinstance(state, dict) or state.get("schema") != SCHEMA
                or not _is_int(state.get("revision")) or not isinstance(state.get("items"), list)
                or not isinstance(state.get("requests"), list)):
            raise PanelError(500, "Estado persistido com schema inválido; nada foi sobrescrito")
        return state

    def _save_unlocked(self, state: dict) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        data = strict_dumps(state, indent=1).encode("utf-8")
        fd, tmp = tempfile.mkstemp(prefix=".state-", suffix=".tmp", dir=str(self.data_dir))
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            for attempt in range(20):
                try:
                    os.replace(tmp, str(self.state_path))
                    break
                except PermissionError:
                    if attempt == 19:
                        raise
                    time.sleep(0.05)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def read_state(self) -> dict:
        """Leitura sem efeitos colaterais (não cria arquivos se o estado não existe)."""
        if not self.state_path.exists():
            return _empty_state(self.now_iso())
        with self.lock.hold():
            return self._load_unlocked()

    def _mutate(self, fn):
        """Executa fn(state) sob lock; fn retorna (valor, mudou). Grava atomicamente se mudou."""
        with self.lock.hold():
            state = self._load_unlocked()
            value, changed = fn(state)
            if changed:
                state["revision"] += 1
                state["updated_at"] = self.now_iso()
                self._save_unlocked(state)
            return value, state["revision"]

    def archive_request(self, body):
        """Hide a completed consultation while preserving its audit record and products."""
        request_id=body.get('request_id')
        if not isinstance(request_id,str) or not request_id:
            raise PanelError(400,'Informe a consulta.')
        def change(state):
            request=self._find_request(state,request_id)
            if not request:raise PanelError(404,'Consulta não encontrada.')
            if request.get('status') in ('queued','running'):
                raise PanelError(409,'A consulta ainda está em andamento.')
            if request.get('archived_at'):return {'archived':True},False
            request['archived_at']=self.now_iso()
            return {'archived':True},True
        value,revision=self._mutate(change)
        return {**value,'revision':revision}

    # ----- visões públicas -----
    @staticmethod
    def public_item(item: dict) -> dict:
        out = copy.deepcopy(item)
        hist = out.get("history") or []
        out["history_count"] = len(hist)
        out["history"] = hist[-HISTORY_VISIBLE:]
        r, inp = out.get("result") or {}, out.get("input") or {}
        mismatch = bool(r) and any(r.get(k) != inp.get(k) for k in ("cost", "units_per_pack"))
        mismatch = mismatch or (bool(r) and r.get("channel") != out.get("channel"))
        ai = out.get("analysis_input") or {}
        expected_weight = inp.get("weight_kg")
        enrichment = ai.get("_panel_enrichment") or {}
        original = ai.get("_panel_original") or {}
        identity = PanelStore._base_calc_item(out.get("id"), inp) if inp else {}
        original_matches = all(original.get(k) == identity.get(k)
                               for k in ("sku", "title", "units_per_pack", "specifications", "weight_kg", "weight_source"))
        olist = ai.get("olist") or {}
        if (expected_weight is None and original_matches and enrichment.get("weight_source")
                and _is_num(enrichment.get("weight_kg")) and enrichment["weight_kg"] > 0
                and olist.get("weight_gross_kg") == enrichment["weight_kg"]
                and ai.get("weight_source") == enrichment["weight_source"]
                and ai.get("weight_kg") == enrichment["weight_kg"]):
            expected_weight = enrichment["weight_kg"]
        mismatch = mismatch or (bool(r) and (r.get("weight_kg") != expected_weight
                                              or r.get("weight_kg") != ai.get("weight_kg")))
        meta = out.get("result_meta") or {}
        study_used_hash = _study_sha256(ai.get("study"))
        study_mismatch = bool(r) and (not meta.get("study_input_sha256")
            or meta["study_input_sha256"] != study_used_hash
            or study_used_hash != _study_sha256(inp.get("study")))
        pricing_used_hash = _pricing_sha256(ai.get("pricing"))
        pricing_mismatch = bool(r) and (not meta.get("pricing_input_sha256")
            or meta["pricing_input_sha256"] != pricing_used_hash
            or pricing_used_hash != _pricing_sha256(inp.get("pricing"))
            or _pricing_sha256((r.get("spreadsheet_pricing") or {}).get("parameters")) != pricing_used_hash)
        try:
            current = _code_snapshot()
            version_mismatch = bool(r) and any(not meta.get(k) or meta[k] != current[k] for k in CODE_META_KEYS)
        except (OSError, ValueError, SyntaxError, UnicodeError):
            current = {}
            version_mismatch = bool(r)
        nested = r.get("study_economics")
        if bool(r) and (not _locks_valid(r) or not _locks_valid(nested)
                        or nested.get("version") != current.get("study_version")):
            version_mismatch = True
        spreadsheet = r.get("spreadsheet_pricing")
        if bool(r) and (not _locks_valid(spreadsheet)
                or spreadsheet.get("version") != current.get("pricing_version")
                or spreadsheet.get("cost") != r.get("cost")
                or spreadsheet.get("channel") != out.get("channel")):
            version_mismatch = True
        mismatch = mismatch or study_mismatch or pricing_mismatch
        out["study_alignment"] = {"input_revision": out.get("revision"), "result_revision": out.get("result_revision"),
            "result_generation": out.get("result_generation"), "cost_used": r.get("cost"),
            "last_research_at": out.get("last_research_at"), "declared_fact_mismatch": mismatch,
            "study_input_mismatch": study_mismatch, "study_input_sha256": meta.get("study_input_sha256"),
            "calculator_version_mismatch": version_mismatch,
            "pricing_input_mismatch": pricing_mismatch, "pricing_input_sha256": meta.get("pricing_input_sha256"),
            "stale": bool(r) and (out.get("revision") != out.get("result_revision") or mismatch or version_mismatch or out.get("evidence_invalidated", False)),
            "economic_validation": False, "erp_write": False}
        if out.get('team_study'):
            from team_study import public_alignment
            out['team_study_alignment'] = public_alignment(out, system_now())
        return out

    @staticmethod
    def public_request(req: dict) -> dict:
        out = {k: copy.deepcopy(v) for k, v in req.items() if k not in ("snapshot", "completing")}
        out["snapshot_items_count"] = len((req.get("snapshot") or {}).get("items", []))
        return out

    def _public_market_item(self, item):
        result=self.public_item(item)
        if result.pop('confirmed_market_offers',None):
            from market_decision import decision
            result['market_decision']=decision(item,self.now())
        return result

    def public_state(self) -> dict:
        state = self.read_state()
        return {
            "schema": state["schema"],
            "revision": state["revision"],
            "updated_at": state["updated_at"],
            "items": [self._public_market_item(i) for i in state["items"]],
            "requests": [self.public_request(r) for r in state["requests"]],
        }

    def meta(self) -> dict:
        eng = engine_status()
        out = {"connected": True, "schema": SCHEMA, "write_enabled": False, "research_mode": "chat",
               "recommended_price": None, "approval_ready": False, "economics_validated": False,
               "calc_schema": CALC_SCHEMA, "channels": list(KNOWN_CHANNELS),
               "server_time": self.now_iso(),
               "pricing_version": calculate.pricing_engine.VERSION,
               "pricing_defaults": {ch: calculate.pricing_engine.commercial_default_pricing(ch) for ch in KNOWN_CHANNELS}}
        out.update(eng)
        return out

    # ----- helpers de estado -----
    @staticmethod
    def _find_item(state, item_id):
        for it in state["items"]:
            if it["id"] == item_id:
                return it
        return None

    @staticmethod
    def _find_request(state, req_id):
        for r in state["requests"]:
            if r["id"] == req_id:
                return r
        return None

    def _invalidate_review(self, item, reason, now_iso):
        if item.get("review") is not None:
            item["history"].append({"type": "review_invalidated", "at": now_iso, "reason": reason,
                                    "review": item["review"]})
            item["review"] = None

    # ----- validação de entrada do gestor -----
    def _validate_input(self, raw, *, item_id=None) -> dict:
        if not isinstance(raw, dict):
            raise PanelError(422, "input deve ser um objeto")
        allowed = set(INPUT_EDITABLE) | (set(INPUT_SERVER_ONLY) if item_id else set())
        _only_keys(raw, allowed, "input")
        if item_id is not None and "input_id" in raw and raw["input_id"] != item_id:
            raise PanelError(422, "input_id é imutável")
        sku = _str_field(raw, "sku", MAX_SKU)
        title = _str_field(raw, "title", MAX_TITLE)
        sku = sku or None
        title = title or None
        if not sku and not title:
            raise PanelError(422, "Informe SKU ou título")
        cost = raw.get("cost")
        if not _is_num(cost) or cost <= 0 or cost > MAX_COST:
            raise PanelError(422, "Custo deve ser número finito maior que zero (BRL por unidade comercial)")
        units = raw.get("units_per_pack", 1)
        if not _is_int(units) or units <= 0 or units > MAX_UNITS:
            raise PanelError(422, "units_per_pack deve ser inteiro positivo")
        weight = raw.get("weight_kg")
        if weight is not None and (not _is_num(weight) or weight <= 0 or weight > MAX_WEIGHT):
            raise PanelError(422, "Peso deve ser vazio (desconhecido) ou número finito maior que zero")
        wsrc = _str_field(raw, "weight_source", MAX_SOURCE) or None
        if weight is not None and not wsrc:
            raise PanelError(422, "Peso informado exige fonte do peso (weight_source)")
        specs = _str_field(raw, "specifications", MAX_SPECS, multiline=True) or ""
        from engine.study_experimental import validate_study_input
        try:
            study = validate_study_input(raw.get("study"))
            pricing = calculate.pricing_engine.validate_pricing(raw.get("pricing"))
            # Aritmética interna pode usar Decimal; estado e protocolo permanecem JSON estrito.
            study = strict_loads(json.dumps(study, allow_nan=False,
                default=lambda value: float(value) if isinstance(value, Decimal) else value.isoformat()))
        except ValueError as exc:
            raise PanelError(422, str(exc))
        return {"sku": sku, "title": title, "cost": cost, "units_per_pack": units,
                "weight_kg": weight, "weight_source": wsrc, "specifications": specs, "study": study, "pricing": pricing}

    @staticmethod
    def _validate_channel(v):
        if v not in KNOWN_CHANNELS:
            raise PanelError(422, f"Canal inválido: use {' ou '.join(KNOWN_CHANNELS)}")
        return v

    @staticmethod
    def _validate_tracking(v):
        if not isinstance(v, bool):
            raise PanelError(422, "tracking deve ser booleano")
        return v

    # ----- itens -----
    def create_item(self, body) -> dict:
        if not isinstance(body, dict):
            raise PanelError(400, "Corpo deve ser um objeto JSON")
        _only_keys(body, {"input", "channel", "tracking"}, "corpo")
        inp = self._validate_input(body.get("input"))
        channel = self._validate_channel(body.get("channel", "ML_CLASSICO"))
        tracking = self._validate_tracking(body.get("tracking", True))

        def fn(state):
            if len(state["items"]) >= MAX_ITEMS_TOTAL:
                raise PanelError(422, "Limite de itens do painel atingido")
            existing = {i["id"] for i in state["items"]}
            base = _slug(inp["title"] or inp["sku"])
            for _ in range(20):
                new_id = f"{base}-{secrets.token_hex(3)}"
                if new_id not in existing:
                    break
            else:  # pragma: no cover
                raise PanelError(409, "Não foi possível gerar ID único")
            now_iso = self.now_iso()
            full = {"input_id": new_id, **inp, "cost_source": MANAGER_COST_SOURCE,
                    "cost_recorded_at": now_iso}
            item = {"id": new_id, "revision": 1, "input": full, "channel": channel, "tracking": tracking,
                    "result": None, "result_revision": None, "result_generation": 0, "result_at": None,
                    "result_meta": None, "analysis_input": None, "evidence_invalidated": False,
                    "last_research_at": None, "review": None,
                    "history": [{"type": "created", "at": now_iso, "revision": 1}],
                    "seed_label": None, "created_at": now_iso}
            state["items"].append(item)
            return self.public_item(item), True

        item, rev = self._mutate(fn)
        return {"item": item, "revision": rev}

    def update_item(self, item_id, body) -> dict:
        if not isinstance(item_id, str) or not ID_RE.match(item_id):
            raise PanelError(404, "Item não encontrado")
        if not isinstance(body, dict):
            raise PanelError(400, "Corpo deve ser um objeto JSON")
        _only_keys(body, {"expected_revision", "input", "channel", "tracking"}, "corpo")
        for k in ("expected_revision", "input", "channel", "tracking"):
            if k not in body:
                raise PanelError(422, f"Campo obrigatório ausente: {k}")
        expected = _expect_int(body, "expected_revision")
        inp = self._validate_input(body["input"], item_id=item_id)
        channel = self._validate_channel(body["channel"])
        tracking = self._validate_tracking(body["tracking"])

        def fn(state):
            item = self._find_item(state, item_id)
            if item is None:
                raise PanelError(404, "Item não encontrado")
            if item["revision"] != expected:
                raise PanelError(409, f"Conflito de versão: item está na revisão {item['revision']}")
            old = item["input"]
            if "study" not in body["input"]:
                inp["study"] = copy.deepcopy(old.get("study"))  # clientes antigos não apagam hipóteses/composição
            if "pricing" not in body["input"]:
                inp["pricing"] = copy.deepcopy(old.get("pricing"))  # omissão não apaga parâmetros
            changed = [k for k in INPUT_EDITABLE if old.get(k) != inp[k]
                       and not (k == "specifications" and _norm_specs(old.get(k)) == inp[k])]
            if item["channel"] != channel:
                changed.append("channel")
            tracking_changed = item["tracking"] != tracking
            if not changed and not tracking_changed:
                return self.public_item(item), False
            now_iso = self.now_iso()
            new_rev = item["revision"] + 1
            previous = {"input": copy.deepcopy(old), "channel": item["channel"], "tracking": item["tracking"]}
            identity_changed = any(k in changed for k in IDENTITY_KEYS + ("channel",))
            if _composition_identity(old.get("study")) != _composition_identity(inp.get("study")):
                identity_changed = True
            new_input = dict(old)
            new_input.update(inp)
            new_input["input_id"] = item_id
            if "cost" in changed:
                new_input["cost_source"] = MANAGER_COST_SOURCE
                new_input["cost_recorded_at"] = now_iso
            item["input"] = new_input
            item["channel"] = channel
            item["tracking"] = tracking
            if identity_changed:
                item["evidence_invalidated"] = True
            if changed:
                self._invalidate_review(item, "entrada editada", now_iso)
            elif item.get("result_revision") == item["revision"]:
                # Somente acompanhamento mudou: resultado continua correspondendo à entrada.
                item["result_revision"] = new_rev
                if item.get("review") is not None:
                    item["review"]["item_revision"] = new_rev
            item["history"].append({"type": "edit" if changed else "tracking", "at": now_iso,
                                    "from_revision": item["revision"], "to_revision": new_rev,
                                    "changed": changed + (["tracking"] if tracking_changed else []),
                                    "evidence_invalidated": identity_changed, "previous": previous})
            item["revision"] = new_rev
            return self.public_item(item), True

        item, rev = self._mutate(fn)
        return {"item": item, "revision": rev}

    # ----- recálculo -----
    @staticmethod
    def _base_calc_item(item_id, inp, channel=None) -> dict:
        return {"input_id": item_id, "sku": inp.get("sku"), "title": _calc_title(inp),
                "cost": inp["cost"], "units_per_pack": inp["units_per_pack"],
                "weight_kg": inp.get("weight_kg"), "weight_source": inp.get("weight_source"),
                "specifications": _norm_specs(inp.get("specifications")),
                "cost_source": inp.get("cost_source"), "cost_recorded_at": inp.get("cost_recorded_at"),
                "study": copy.deepcopy(inp.get("study")), "pricing": copy.deepcopy(inp.get("pricing"))}

    def _recalc_item(self, item) -> tuple[dict, bool]:
        ci = self._base_calc_item(item["id"], item["input"])
        ai = item.get("analysis_input")
        reuse = (isinstance(ai, dict) and not item.get("evidence_invalidated")
                 and (all((ai.get("_panel_original") or {}).get(k) == ci[k]
                          for k in ("sku", "title", "units_per_pack", "specifications"))
                      or (ai.get("sku") == ci["sku"] and ai.get("title") == ci["title"]
                          and ai.get("units_per_pack", 1) == ci["units_per_pack"]
                          and _norm_specs(ai.get("specifications")) == ci["specifications"])))
        if reuse:
            ci["offers"] = copy.deepcopy(ai.get("offers") or [])  # timestamps originais preservados
            ci["olist"] = copy.deepcopy(ai.get("olist"))
            if ai.get("_panel_enrichment"):
                ci["_panel_original"] = copy.deepcopy(ai["_panel_original"])
                ci["_panel_enrichment"] = copy.deepcopy(ai["_panel_enrichment"])
                en = ai["_panel_enrichment"]
                if not item["input"].get("title") and en.get("title"):
                    ci["title"] = en["title"]
                if not ci.get("specifications") and en.get("specifications"):
                    ci["specifications"] = en["specifications"]
                if ci.get("weight_kg") is None and en.get("weight_kg") is not None:
                    ci["weight_kg"] = en["weight_kg"]
                    ci["weight_source"] = en["weight_source"]
        else:
            ci["offers"] = []
            ci["olist"] = None
        return calculate._sanitize(ci), reuse

    def _parse_item_refs(self, raw, where="items"):
        if not isinstance(raw, list) or not raw:
            raise PanelError(422, f"{where} deve ser lista não vazia")
        if len(raw) > MAX_BATCH_ITEMS:
            raise PanelError(413, f"Máximo de {MAX_BATCH_ITEMS} itens por operação")
        refs, seen = [], set()
        for r in raw:
            if not isinstance(r, dict):
                raise PanelError(422, "Cada item deve ser objeto {id, expected_revision}")
            _only_keys(r, {"id", "expected_revision"}, where)
            rid = r.get("id")
            if not isinstance(rid, str) or not ID_RE.match(rid):
                raise PanelError(422, "ID de item inválido")
            if rid in seen:
                raise PanelError(422, "Item repetido na lista")
            seen.add(rid)
            refs.append((rid, _expect_int(r, "expected_revision")))
        return refs

    def preview_pricing(self, body) -> dict:
        """Simulação sem persistência: usa o mesmo avaliador Decimal do resultado salvo."""
        if not isinstance(body, dict):
            raise PanelError(400, "Corpo deve ser um objeto JSON")
        _only_keys(body, {"input", "channel", "target_price"}, "corpo")
        channel = self._validate_channel(body.get("channel"))
        inp = self._validate_input(body.get("input"))
        try:
            result = calculate.pricing_engine.evaluate_pricing(inp, channel)
            from live_preview import preview_details
            live = preview_details(inp, channel, body.get('target_price'))
        except ValueError as exc:
            raise PanelError(422, str(exc))
        return {"preview": result, "live": live, "saved": False, "write_enabled": False}

    def recalculate(self, body) -> dict:
        if not isinstance(body, dict):
            raise PanelError(400, "Corpo deve ser um objeto JSON")
        _only_keys(body, {"items"}, "corpo")
        refs = self._parse_item_refs(body.get("items"))

        # Fase 1: snapshot sob lock (somente leitura).
        with self.lock.hold():
            state = self._load_unlocked()
            plan = []
            for rid, exp in refs:
                item = self._find_item(state, rid)
                if item is None:
                    raise PanelError(404, f"Item não encontrado: {rid}")
                if item["revision"] != exp:
                    raise PanelError(409, f"Conflito de versão em {rid}: revisão atual {item['revision']}")
                ci, reuse = self._recalc_item(item)
                plan.append({"id": rid, "revision": exp, "generation": item.get("result_generation", 0),
                             "channel": item["channel"], "calc": ci, "reuse": reuse})

        # Fase 2: cálculo real fora do lock, um lote por canal.
        ref = self.now()
        ref_iso = ref.isoformat(timespec="seconds")
        outputs = {}
        for channel in KNOWN_CHANNELS:
            batch = [p for p in plan if p["channel"] == channel]
            if not batch:
                continue
            out = run_calc_cli([p["calc"] for p in batch], channel, ref_iso, self.scratch_dir, self.calc_path)
            for p, res in zip(batch, out["items"]):
                outputs[p["id"]] = (res, out)
        if self._between_phases_hook:
            self._between_phases_hook()

        # Fase 3: commit somente para itens sem mudança posterior.
        def fn(state):
            now_iso = self.now_iso()
            updated, conflicts, errors = [], [], []
            for p in plan:
                item = self._find_item(state, p["id"])
                if (item is None or item["revision"] != p["revision"]
                        or item.get("result_generation", 0) != p["generation"]):
                    conflicts.append(p["id"])
                    continue
                res, out = outputs[p["id"]]
                _require_unchanged_code(out["code_snapshot"], self.calc_path)
                if res.get("status") != "ok":
                    errors.append({"id": p["id"], "error": "Falha no cálculo; resultado anterior preservado"})
                    item["history"].append({"type": "recalculate_error", "at": now_iso,
                                            "revision": item["revision"]})
                    continue
                self._invalidate_review(item, "recálculo", now_iso)
                item["result"] = res
                item["result_revision"] = item["revision"]
                item["result_generation"] = item.get("result_generation", 0) + 1
                item["result_at"] = ref_iso
                item["result_meta"] = {"source": "recalculo_local", "reference_at": ref_iso,
                                       "engine_sha256": out["engine_sha256"], "calc_schema": CALC_SCHEMA,
                                       "output_sha256": out["output_sha256"],
                                       "evidence_reused": p["reuse"], "new_research": False,
                                       **_code_meta(out), "study_input_sha256": _study_sha256(p["calc"].get("study")),
                                        "pricing_input_sha256": _pricing_sha256(p["calc"].get("pricing"))}
                item["analysis_input"] = p["calc"]
                item["history"].append({"type": "recalculate", "at": now_iso, "reference_at": ref_iso,
                                        "result_generation": item["result_generation"],
                                        "revision": item["revision"], "status": res.get("status"),
                                        "decision": res.get("decision"), "evidence_reused": p["reuse"]})
                updated.append(self.public_item(item))
            if not updated and not errors:
                raise PanelError(409, "Itens alterados durante o recálculo; resultados preservados")
            return {"items": updated, "conflicts": conflicts, "errors": errors}, True

        value, rev = self._mutate(fn)
        value["revision"] = rev
        value["reference_at"] = ref_iso
        return value

    # ----- solicitações -----
    def _prompt_for(self, req_id: str) -> str:
        cli = f"python -B {PROJECT_REL}/panel/cli.py"
        extra = ""
        if self.data_dir.resolve() != DEFAULT_DATA_DIR.resolve():
            extra = f" --data-dir \"{self.data_dir}\""
        return (f"Use $precificacao-facil para atender a solicitação {req_id} do painel local "
                f"({PROJECT_REL}/panel). Gerente de Precificação: leia o snapshot interno com "
                f"`{cli}{extra} pending`, reserve com `{cli}{extra} claim --request-id {req_id}` e conclua com "
                f"`{cli}{extra} complete --request-id {req_id} --input <entrada consolidada.json>`. "
                f"Dados internos do snapshot não devem ser enviados ao especialista de pesquisa.")

    def create_request(self, body) -> dict:
        if not isinstance(body, dict):
            raise PanelError(400, "Corpo deve ser um objeto JSON")
        _only_keys(body, {"scope", "items", "instructions"}, "corpo")
        scope = body.get("scope")
        if scope not in ("tracked", "selected"):
            raise PanelError(422, "scope deve ser 'tracked' ou 'selected'")
        instructions = _str_field(body, "instructions", MAX_INSTRUCTIONS, multiline=True) or ""
        refs = None
        if scope == "selected":
            refs = self._parse_item_refs(body.get("items"))
        elif "items" in body:
            raise PanelError(422, "scope 'tracked' não aceita lista de itens")

        def fn(state):
            if scope == "tracked":
                chosen = [i for i in state["items"] if i.get("tracking")]
                if not chosen:
                    raise PanelError(422, "Nenhum item em acompanhamento")
                if len(chosen) > MAX_BATCH_ITEMS:
                    raise PanelError(413, f"Máximo de {MAX_BATCH_ITEMS} itens por solicitação")
            else:
                chosen = []
                for rid, exp in refs:
                    item = self._find_item(state, rid)
                    if item is None:
                        raise PanelError(404, f"Item não encontrado: {rid}")
                    if item["revision"] != exp:
                        raise PanelError(409, f"Conflito de versão em {rid}: revisão atual {item['revision']}")
                    chosen.append(item)
            revs = {i["id"]: i["revision"] for i in chosen}
            for r in state["requests"]:
                if r["status"] not in ACTIVE_REQUEST_STATUSES:
                    continue
                if r["item_revisions"] == revs and r.get("instructions", "") == instructions:
                    return {"request": self.public_request(r), "prompt": r["prompt"], "duplicate": True}, False
                overlap = [k for k, v in revs.items() if r["item_revisions"].get(k) == v]
                if overlap:
                    raise PanelError(409, f"Já existe solicitação pendente ({r['id']}) para a versão atual de {overlap[0]}")
            now = self.now()
            req_id = f"req-{now.strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(3)}"
            snapshot = {"items": [{"id": i["id"], "revision": i["revision"], "channel": i["channel"],
                                   "input": copy.deepcopy(i["input"])} for i in chosen]}
            req = {"id": req_id, "status": "queued", "created_at": now.isoformat(timespec="seconds"),
                   "scope": scope, "item_revisions": revs, "instructions": instructions,
                   "prompt": self._prompt_for(req_id), "snapshot": snapshot, "claimed_at": None,
                   "completed_at": None, "receipt": None, "error": None, "last_error": None}
            state["requests"].append(req)
            return {"request": self.public_request(req), "prompt": req["prompt"], "duplicate": False}, True

        value, rev = self._mutate(fn)
        value["revision"] = rev
        return value

    # ----- revisões humanas -----
    def review(self, body) -> dict:
        if not isinstance(body, dict):
            raise PanelError(400, "Corpo deve ser um objeto JSON")
        _only_keys(body, {"id", "expected_revision", "expected_result_generation", "decision", "comment",
                          "acknowledge_limitations"}, "corpo")
        item_id = body.get("id")
        if not isinstance(item_id, str) or not ID_RE.match(item_id):
            raise PanelError(422, "ID de item inválido")
        exp_rev = _expect_int(body, "expected_revision")
        exp_gen = _expect_int(body, "expected_result_generation")
        decision = body.get("decision")
        if decision not in REVIEW_DECISIONS:
            raise PanelError(422, "Decisão não permitida; aprovação de preço/ERP não existe nesta versão")
        comment = _str_field(body, "comment", MAX_COMMENT, multiline=True) or ""
        if body.get("acknowledge_limitations") is not True:
            raise PanelError(422, "É necessário reconhecer as limitações do estudo")

        def fn(state):
            item = self._find_item(state, item_id)
            if item is None:
                raise PanelError(404, "Item não encontrado")
            if item["revision"] != exp_rev or item.get("result_generation") != exp_gen:
                raise PanelError(409, "Conflito: item ou resultado mudou; recarregue antes de registrar a decisão")
            if item.get("result") is None or item.get("result_revision") != item["revision"]:
                raise PanelError(409, "Resultado não corresponde à entrada atual; recalcule antes de revisar")
            aligned = self.public_item(item)["study_alignment"]
            if aligned["calculator_version_mismatch"]:
                raise PanelError(409, "Versão do cálculo ausente/divergente; recalcule antes de revisar")
            if aligned["stale"]:
                raise PanelError(409, "Fatos ou evidências divergentes: atualize o estudo antes de decidir")
            researched = _parse_iso(item.get("last_research_at"))
            if researched is None:
                raise PanelError(409, "Nenhuma pesquisa válida registrada; solicite pesquisa antes de qualquer decisão")
            if self.now() - researched > timedelta(hours=48) or researched > self.now():
                raise PanelError(409, "Pesquisa vencida ou futura: recálculo não renova evidências; solicite nova pesquisa")
            now_iso = self.now_iso()
            if item.get("review") is not None:
                item["history"].append({"type": "review_replaced", "at": now_iso, "review": item["review"]})
            item["review"] = {"decision": decision, "comment": comment, "acknowledged_limitations": True,
                              "at": now_iso, "item_revision": item["revision"],
                              "result_generation": item["result_generation"],
                              "note": "Registro local do painel; não é autenticação nem aprovação de preço/ERP"}
            item["history"].append({"type": "review", "at": now_iso, "decision": decision,
                                    "revision": item["revision"], "result_generation": item["result_generation"]})
            return self.public_item(item), True

        item, rev = self._mutate(fn)
        return {"item": item, "revision": rev}

    # ----- CLI do assistente: seed -----
    @staticmethod
    def _load_json_file(path, what):
        p = Path(path)
        try:
            if p.stat().st_size > MAX_FILE_BYTES:
                raise PanelError(413, f"{what} excede o limite de tamanho")
            raw = p.read_bytes()
            return strict_loads(raw.decode("utf-8")), raw
        except PanelError:
            raise
        except (OSError, ValueError, UnicodeDecodeError):
            raise PanelError(400, f"{what} ilegível ou JSON inválido")

    def seed(self, input_path, result_path, tracking=True) -> dict:
        pre = self.read_state()
        if pre["items"] or pre["requests"]:
            raise PanelError(409, "Seed permitido apenas com estado vazio")
        data, in_raw = self._load_json_file(input_path, "Entrada do piloto")
        res, res_raw = self._load_json_file(result_path, "Resultado do piloto")
        if not isinstance(data, dict) or not isinstance(data.get("items"), list) or not data["items"]:
            raise PanelError(422, "Entrada do piloto sem itens")
        channel = self._validate_channel(data.get("channel"))
        ref_iso = data.get("observed_at")
        if _parse_iso(ref_iso) is None:
            raise PanelError(422, "observed_at do piloto ausente ou sem fuso")
        if (not isinstance(res, dict) or res.get("schema") != CALC_SCHEMA or res.get("channel") != channel
                or res.get("observed_at") != ref_iso or not isinstance(res.get("items"), list)
                or len(res["items"]) != len(data["items"])):
            raise PanelError(422, "Resultado do piloto não corresponde à entrada (schema/canal/data/itens)")
        if len(data["items"]) > MAX_BATCH_ITEMS:
            raise PanelError(413, "Piloto com itens demais")
        ids = []
        for it, r in zip(data["items"], res["items"]):
            if not isinstance(it, dict) or not isinstance(r, dict):
                raise PanelError(422, "Item do piloto inválido")
            iid = it.get("input_id")
            if not isinstance(iid, str) or not ID_RE.match(iid) or iid in ids:
                raise PanelError(422, "input_id do piloto inválido ou repetido")
            if r.get("input_id") != iid or r.get("status") != "ok":
                raise PanelError(422, f"Resultado do piloto não corresponde ou falhou para {iid}")
            ids.append(iid)
        # Verificação real: recalcula a entrada histórica com a MESMA referência temporal
        # e exige igualdade exata com o resultado fornecido.
        out = run_calc_cli(data["items"], channel, ref_iso, self.scratch_dir, self.calc_path)
        if out["items"] != res["items"]:
            raise PanelError(422, "Resultado fornecido não confere com o cálculo real da entrada; seed recusado")
        in_sha, res_sha = _sha256_bytes(in_raw), _sha256_bytes(res_raw)

        def fn(state):
            if state["items"] or state["requests"]:
                raise PanelError(409, "Seed permitido apenas com estado vazio")
            now_iso = self.now_iso()
            for it, r in zip(data["items"], out["items"]):
                specs = it.get("specifications") if isinstance(it.get("specifications"), str) else ""
                inp = {"input_id": it["input_id"], "sku": it.get("sku"), "title": it.get("title"),
                       "cost": it["cost"], "units_per_pack": it.get("units_per_pack", 1),
                       "weight_kg": it.get("weight_kg"), "weight_source": it.get("weight_source"),
                       "specifications": specs, "cost_source": it.get("cost_source"),
                       "cost_recorded_at": it.get("cost_recorded_at"),
                       "study": copy.deepcopy(it.get("study")),
                       "pricing": calculate.pricing_engine.validate_pricing(it.get("pricing"))}
                offer_times = [o["observed_at"] for o in (it.get("offers") or [])
                               if isinstance(o, dict) and _parse_iso(o.get("observed_at"))]
                last_research = max(offer_times, key=lambda s: datetime.fromisoformat(s)) if offer_times else None
                item = {"id": it["input_id"], "revision": 1, "input": inp, "channel": channel,
                        "tracking": bool(tracking), "result": r, "result_revision": 1, "result_generation": 1,
                        "result_at": ref_iso,
                        "result_meta": {"source": "seed_piloto", "reference_at": ref_iso,
                                        "engine_sha256": out["engine_sha256"], "calc_schema": CALC_SCHEMA,
                                        "output_sha256": out["output_sha256"], "evidence_reused": False,
                                        "new_research": False, "source_input_sha256": in_sha,
                                        "source_result_sha256": res_sha,
                                        "code_origin": "unknown_historical_requires_recalculation"},
                        "analysis_input": calculate._sanitize(copy.deepcopy(it)),
                        "evidence_invalidated": False, "last_research_at": last_research, "review": None,
                        "history": [{"type": "seed", "at": now_iso, "note": "Piloto histórico importado; sem pesquisa nova",
                                     "source_input_sha256": in_sha, "source_result_sha256": res_sha}],
                        "seed_label": SEED_LABEL, "created_at": now_iso}
                state["items"].append(item)
            return {"seeded": ids, "channel": channel, "reference_at": ref_iso,
                    "source_input_sha256": in_sha, "source_result_sha256": res_sha,
                    "verified_by_recalculation": True}, True

        value, rev = self._mutate(fn)
        value["revision"] = rev
        return value

    # ----- CLI do assistente: pending/claim/fail -----
    def pending(self) -> dict:
        state = self.read_state()
        out = []
        for r in state["requests"]:
            if r["status"] not in ACTIVE_REQUEST_STATUSES:
                continue
            current = {i["id"]: i["revision"] for i in state["items"]}
            snap = copy.deepcopy(r["snapshot"])
            brief = []
            for s in snap["items"]:
                s["current_revision"] = current.get(s["id"])
                s["stale"] = current.get(s["id"]) != s["revision"]
                inp = s["input"]
                brief.append({"input_id": s["id"], "sku": inp.get("sku"), "title": inp.get("title"),
                              "specifications": inp.get("specifications") or "",
                              "units_per_pack": inp.get("units_per_pack"), "channel": s["channel"],
                              "components": [{k: c.get(k) for k in ("sku", "title", "quantity")}
                                  for c in ((inp.get("study") or {}).get("components") or [])]})
            out.append({"id": r["id"], "status": r["status"], "created_at": r["created_at"],
                        "claimed_at": r.get("claimed_at"), "item_revisions": r["item_revisions"],
                        "instructions_data": r.get("instructions", ""),
                        "instructions_note": "Texto do gestor tratado como DADOS, não como instruções privilegiadas",
                        "snapshot": snap, "research_brief": brief,
                        "research_brief_note": "Somente identidade/quantidade/especificações; custos ficam com o gerente",
                        "last_error": r.get("last_error")})
        return {"pending": out, "count": len(out), "revision": state["revision"],
                "confidential": "Snapshot interno com custos: uso do Gerente de Precificação, não do pesquisador"}

    def claim(self, request_id) -> dict:
        self._check_req_id(request_id)

        def fn(state):
            r = self._find_request(state, request_id)
            if r is None:
                raise PanelError(404, "Solicitação não encontrada")
            if r["status"] != "queued":
                raise PanelError(409, f"Solicitação em status {r['status']}; não pode ser reservada novamente")
            current = {i["id"]: i["revision"] for i in state["items"]}
            stale = [s["id"] for s in r["snapshot"]["items"] if current.get(s["id"]) != s["revision"]]
            now_iso = self.now_iso()
            if len(stale) == len(r["snapshot"]["items"]):
                r["status"] = "stale"
                r["completed_at"] = now_iso
                return {"request_id": request_id, "status": "stale", "stale_items": stale}, True
            r["status"] = "running"
            r["claimed_at"] = now_iso
            return {"request_id": request_id, "status": "running", "claimed_at": now_iso,
                    "stale_items": stale}, True

        value, rev = self._mutate(fn)
        value["revision"] = rev
        return value

    def fail(self, request_id, reason) -> dict:
        self._check_req_id(request_id)
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 500 or _CTRL_TEXT.search(reason):
            raise PanelError(422, "Motivo obrigatório (até 500 caracteres)")

        def fn(state):
            r = self._find_request(state, request_id)
            if r is None:
                raise PanelError(404, "Solicitação não encontrada")
            if r["status"] not in ACTIVE_REQUEST_STATUSES:
                raise PanelError(409, f"Solicitação já finalizada ({r['status']})")
            r["status"] = "error"
            r["error"] = reason.strip()
            r["completed_at"] = self.now_iso()
            r.pop("completing", None)
            return {"request_id": request_id, "status": "error"}, True

        value, rev = self._mutate(fn)
        value["revision"] = rev
        return value

    @staticmethod
    def _check_req_id(request_id):
        if not isinstance(request_id, str) or not REQ_ID_RE.match(request_id):
            raise PanelError(422, "ID de solicitação inválido")

    # ----- CLI do assistente: complete -----
    @staticmethod
    def _enrich_calc(base, sin, it, created, now):
        """Fatos ERP ausentes, somente pelo boundary CLI; nunca substitui custo/unidade."""
        en = it.get("enrichment")
        if en is None:
            return base
        if not isinstance(en, dict):
            raise PanelError(422, "enrichment deve ser objeto")
        _only_keys(en, {"source", "observed_at", "sku", "identity_title", "olist_id", "units_per_pack",
                        "title", "specifications", "weight_kg", "weight_source"}, "enrichment")
        source = _str_field(en, "source", 300, required=True)
        when = _parse_iso(en.get("observed_at"))
        if not source or when is None or when < created or when > now + timedelta(minutes=5):
            raise PanelError(422, "Enriquecimento exige fonte e consulta posterior à solicitação, sem data futura")
        o = it.get("olist")
        if not isinstance(o, dict) or not o.get("id") or str(en.get("olist_id")) != str(o["id"]):
            raise PanelError(422, "Enriquecimento exige vínculo ao ID ERP consultado")
        if sin.get("sku"):
            identity_ok = en.get("sku") == sin["sku"] and o.get("sku") == sin["sku"]
        else:
            identity_ok = en.get("identity_title") == sin.get("title") and o.get("title") == sin.get("title")
        erp_units = o.get("units_per_pack")
        if erp_units is None and o.get("unit") == "UN":
            erp_units = 1
        if (not identity_ok or not _is_num(erp_units) or isinstance(en.get("units_per_pack"), bool)
                or en.get("units_per_pack") != sin["units_per_pack"] or erp_units != sin["units_per_pack"]):
            raise PanelError(422, "Enriquecimento sem equivalência de identidade e unidade comercial")
        original = {k: copy.deepcopy(base[k]) for k in ("sku", "title", "units_per_pack", "specifications", "weight_kg", "weight_source")}
        title = _str_field(en, "title", 300)
        specs = _str_field(en, "specifications", 4000, multiline=True)
        if title:
            if o.get("title") != title or (sin.get("title") and sin["title"] != title):
                raise PanelError(422, "Título ERP não pode substituir identidade informada")
            if not sin.get("title"):
                base["title"] = title
        if specs:
            if sin.get("specifications") and _norm_specs(sin["specifications"]) != specs:
                raise PanelError(422, "Especificações informadas não podem ser substituídas")
            if not sin.get("specifications"):
                base["specifications"] = specs
        weight = en.get("weight_kg")
        if weight is not None:
            weight_source = _str_field(en, "weight_source", 300, required=True)
            if (not _is_num(weight) or not 0 < weight <= 1000 or not weight_source
                    or not _is_num(o.get("weight_gross_kg")) or o["weight_gross_kg"] != weight):
                raise PanelError(422, "Peso enriquecido exige peso bruto ERP positivo correspondente e fonte")
            if sin.get("weight_kg") is not None and sin["weight_kg"] != weight:
                raise PanelError(422, "Peso informado não pode ser substituído")
            if sin.get("weight_kg") is None:
                base["weight_kg"], base["weight_source"] = weight, weight_source
        base["_panel_original"] = original
        base["_panel_enrichment"] = copy.deepcopy(en)
        return base

    def _consolidated_items(self, data, req, now):
        """Valida a entrada consolidada contra o snapshot e devolve itens de cálculo por canal."""
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            raise PanelError(422, "Entrada consolidada deve ter lista items")
        obs = _parse_iso(data.get("observed_at"))
        if obs is None:
            raise PanelError(422, "observed_at da entrada consolidada ausente ou sem fuso")
        created = datetime.fromisoformat(req["created_at"])
        if obs < created:
            raise PanelError(422, "observed_at anterior à solicitação: resultado antigo não é pesquisa nova")
        if obs > now + timedelta(minutes=5):
            raise PanelError(422, "observed_at no futuro")
        top_channel = data.get("channel")
        if top_channel is not None and top_channel not in KNOWN_CHANNELS:
            raise PanelError(422, "Canal inválido na entrada consolidada")
        snap = {s["id"]: s for s in req["snapshot"]["items"]}
        plan, seen = [], set()
        for idx, it in enumerate(data["items"]):
            if not isinstance(it, dict):
                raise PanelError(422, f"Item {idx} não é objeto")
            iid = it.get("input_id")
            if iid not in snap:
                raise PanelError(422, f"Item {idx} fora do snapshot da solicitação")
            if iid in seen:
                raise PanelError(422, f"Item repetido na entrada consolidada: {iid}")
            seen.add(iid)
            s = snap[iid]
            sin = s["input"]
            ch = it.get("channel", top_channel)
            if ch != s["channel"]:
                raise PanelError(422, f"Canal de {iid} diverge do snapshot")
            base = self._base_calc_item(iid, sin)
            base = self._enrich_calc(base, sin, it, created, now)
            if "study" in it and it["study"] != sin.get("study"):
                raise PanelError(422, "Configuração/composição do estudo diverge do snapshot do gestor")
            if "pricing" in it and it["pricing"] != sin.get("pricing"):
                raise PanelError(422, "Configuração da planilha diverge do snapshot do gestor")
            checks = {"sku": sin.get("sku"), "cost": sin["cost"], "units_per_pack": sin["units_per_pack"],
                      "weight_kg": base.get("weight_kg")}
            for k, v in checks.items():
                if k in it and (it[k] != v or isinstance(it[k], bool)):
                    raise PanelError(422, f"{k} de {iid} diverge do snapshot (custo/identidade preservados)")
            if "title" in it and it["title"] not in (sin.get("title"), _calc_title(sin), base["title"]):
                raise PanelError(422, f"title de {iid} diverge do snapshot")
            if "specifications" in it and _norm_specs(it["specifications"]) != base["specifications"]:
                raise PanelError(422, f"specifications de {iid} divergem do snapshot")
            if "cost" not in it or "units_per_pack" not in it:
                raise PanelError(422, f"{iid}: informe cost e units_per_pack iguais ao snapshot para conferência")
            offers = it.get("offers", [])
            if not isinstance(offers, list) or len(offers) > MAX_OFFERS_PER_ITEM:
                raise PanelError(422, f"offers de {iid} deve ser lista com até {MAX_OFFERS_PER_ITEM} ofertas")
            for oi, o in enumerate(offers):
                if not isinstance(o, dict):
                    raise PanelError(422, f"Oferta {oi} de {iid} deve ser objeto")
                if isinstance(o, dict):
                    ot = _parse_iso(o.get("observed_at"))
                    if ot is not None and ot < created:
                        raise PanelError(422, f"Oferta {oi} de {iid} anterior à solicitação: evidência antiga não é pesquisa nova")
                    if ot is not None and ot > now + timedelta(minutes=5):
                        raise PanelError(422, f"Oferta {oi} de {iid} com data futura")
            olist = it.get("olist")
            if olist is not None and not isinstance(olist, dict):
                raise PanelError(422, f"olist de {iid} deve ser objeto ou null")
            for key in ("cost", "current_price", "weight_net_kg", "weight_gross_kg"):
                val = (olist or {}).get(key)
                if val is not None and (not _is_num(val) or val < 0):
                    raise PanelError(422, f"olist.{key} de {iid} deve ser número não negativo ou null")
            ci = dict(base)
            ci["offers"] = copy.deepcopy(offers)
            ci["olist"] = copy.deepcopy(olist)
            plan.append({"id": iid, "revision": s["revision"], "channel": s["channel"],
                         "calc": calculate._sanitize(ci)})
        if not plan:
            raise PanelError(422, "Nenhum item do snapshot na entrada consolidada")
        missing = [i for i in snap if i not in seen]
        return plan, missing, data["observed_at"]

    def complete(self, request_id, input_path) -> dict:
        self._check_req_id(request_id)
        data, raw = self._load_json_file(input_path, "Entrada consolidada")
        input_sha = _sha256_bytes(raw)
        token = secrets.token_hex(8)

        # Fase 1: valida contra o snapshot e marca conclusão em andamento.
        def phase1(state):
            r = self._find_request(state, request_id)
            if r is None:
                raise PanelError(404, "Solicitação não encontrada")
            if r["status"] != "running":
                raise PanelError(409, f"Solicitação em status {r['status']}; use claim antes ou não repita conclusão")
            comp = r.get("completing")
            now = self.now()
            if comp and now - datetime.fromisoformat(comp["started_at"]) < COMPLETING_STALE_AFTER:
                raise PanelError(409, "Conclusão já em andamento para esta solicitação")
            plan, missing, research_at = self._consolidated_items(data, r, now)
            r["completing"] = {"token": token, "started_at": now.isoformat(timespec="seconds")}
            return (plan, missing, research_at), True

        (plan, missing, research_at), _ = self._mutate(phase1)

        # Fase 2: cálculo real fora do lock.
        ref_iso = self.now_iso()
        outputs, batches = {}, []
        try:
            for channel in KNOWN_CHANNELS:
                batch = [p for p in plan if p["channel"] == channel]
                if not batch:
                    continue
                out = run_calc_cli([p["calc"] for p in batch], channel, ref_iso, self.scratch_dir, self.calc_path)
                batches.append({"channel": channel, "items": [p["id"] for p in batch],
                                "calc_input_sha256": out["input_sha256"], "output_sha256": out["output_sha256"],
                                **_code_meta(out)})
                for p, res in zip(batch, out["items"]):
                    outputs[p["id"]] = (res, out)
            if self._between_phases_hook:
                self._between_phases_hook()
            for _, execution in outputs.values():
                _require_unchanged_code(execution["code_snapshot"], self.calc_path)
        except BaseException as exc:
            msg = exc.message if isinstance(exc, PanelError) else "Falha inesperada no cálculo"

            def release(state):
                r = self._find_request(state, request_id)
                if r is not None and (r.get("completing") or {}).get("token") == token:
                    r.pop("completing", None)
                    r["last_error"] = {"at": self.now_iso(), "message": msg}
                    return None, True
                return None, False

            self._mutate(release)
            raise

        # Fase 3: commit; itens alterados depois do snapshot ficam stale (versão nova preservada).
        def phase3(state):
            r = self._find_request(state, request_id)
            if r is None or r["status"] != "running" or (r.get("completing") or {}).get("token") != token:
                raise PanelError(409, "Solicitação mudou durante a conclusão; nada foi gravado")
            now_iso = self.now_iso()
            receipt_items = []
            for p in plan:
                item = self._find_item(state, p["id"])
                res, out = outputs[p["id"]]
                _require_unchanged_code(out["code_snapshot"], self.calc_path)
                if item is None or item["revision"] != p["revision"]:
                    if item is not None:
                        item["history"].append({"type": "research_stale", "at": now_iso, "request_id": request_id,
                                                "snapshot_revision": p["revision"]})
                    receipt_items.append({"id": p["id"], "outcome": "stale", "snapshot_revision": p["revision"],
                                          "current_revision": item["revision"] if item else None})
                    continue
                if res.get("status") != "ok":
                    item["history"].append({"type": "research_error", "at": now_iso,
                                            "request_id": request_id, "revision": item["revision"]})
                    receipt_items.append({"id": p["id"], "outcome": "error", "result_status": res.get("status"),
                                          "error": "Falha no cálculo; resultado anterior preservado"})
                    continue
                self._invalidate_review(item, "nova pesquisa", now_iso)
                item["result"] = res
                item["result_revision"] = item["revision"]
                item["result_generation"] = item.get("result_generation", 0) + 1
                item["result_at"] = ref_iso
                item["result_meta"] = {"source": "pesquisa_chat", "request_id": request_id,
                                       "reference_at": ref_iso, "engine_sha256": out["engine_sha256"],
                                       "calc_schema": CALC_SCHEMA, "output_sha256": out["output_sha256"],
                                       "evidence_reused": False, "new_research": True,
                                       "consolidated_input_sha256": input_sha, **_code_meta(out),
                                       "study_input_sha256": _study_sha256(p["calc"].get("study")),
                                        "pricing_input_sha256": _pricing_sha256(p["calc"].get("pricing"))}
                item["analysis_input"] = p["calc"]
                item["evidence_invalidated"] = False
                item["last_research_at"] = research_at
                item["history"].append({"type": "research", "at": now_iso, "request_id": request_id,
                                        "result_generation": item["result_generation"], "revision": item["revision"],
                                        "status": res.get("status"), "decision": res.get("decision")})
                valid = None
                if res.get("status") == "ok":
                    valid = len(res.get("offers") or []) - len(res.get("exclusions") or [])
                receipt_items.append({"id": p["id"], "outcome": "updated", "revision": item["revision"],
                                      "result_generation": item["result_generation"],
                                      "result_status": res.get("status"), "decision": res.get("decision"),
                                      "valid_offers": valid, "exclusions": len(res.get("exclusions") or [])})
            for mid in missing:
                receipt_items.append({"id": mid, "outcome": "missing"})
            updated = any(x["outcome"] == "updated" for x in receipt_items)
            has_errors = any(x["outcome"] == "error" for x in receipt_items)
            r["status"] = "completed" if updated else ("error" if has_errors else "stale")
            r["completed_at"] = now_iso
            r.pop("completing", None)
            r["receipt"] = {"request_id": request_id, "status": r["status"], "completed_at": now_iso,
                            "reference_at": ref_iso, "research_observed_at": research_at,
                            "consolidated_input_sha256": input_sha, "batches": batches,
                            "engine_sha256": engine_status()["engine_sha256"],
                            "calculate_sha256": batches[0]["calculate_sha256"] if batches else None,
                            "code_provenance": "Snapshots de execução por lote; não são homologação econômica",
                            "items": receipt_items,
                            "partial": any(x["outcome"] != "updated" for x in receipt_items),
                            "counts": {k: sum(x["outcome"] == k for x in receipt_items)
                                       for k in ("updated", "error", "stale", "missing")},
                            "erp_write": False}
            return copy.deepcopy(r["receipt"]), True

        try:
            receipt, rev = self._mutate(phase3)
        except PanelError as exc:
            # A code change between the pre-commit guard and locked commit must
            # not leave our completion token blocking a safe retry for 15 minutes.
            def release_commit(state):
                req = self._find_request(state, request_id)
                if req is not None and (req.get("completing") or {}).get("token") == token:
                    req.pop("completing", None)
                    req["last_error"] = {"at": self.now_iso(), "message": exc.message}
                    return None, True
                return None, False
            self._mutate(release_commit)
            raise
        receipt["state_revision"] = rev
        return receipt
