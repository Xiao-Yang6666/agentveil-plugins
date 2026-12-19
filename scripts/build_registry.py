#!/usr/bin/env python3
"""Validate plugin manifests, build deterministic .avplugin archives, and emit registry.json."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLUGINS_DIR = ROOT / "plugins"
PACKAGES_DIR = ROOT / "packages"
REGISTRY_PATH = ROOT / "registry.json"

REPO_SLUG = "Xiao-Yang6666/agentveil-plugins"
RAW_BASE = f"https://raw.githubusercontent.com/{REPO_SLUG}/main"

ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,80}$")
SEMVER_RE = re.compile(r"^v?\d+\.\d+\.\d+$")
VALID_SCOPES = {"project", "global"}
VALID_RUNTIMES = {"declarative", "python", "node"}
VALID_TYPES = {"recording", "script", "sdk", "workflow", "suite"}
VALID_CATEGORIES = {"login", "scrape", "automation", "ops", "devtools", "other"}
VALID_MENU_SLOTS = {"project_menu", "global_menu", "profile_action"}
VALID_INPUT_TYPES = {
    "text",
    "url",
    "number",
    "checkbox",
    "select",
    "textarea",
    "secret",
    "secret_textarea",
}
VALID_NODE_TYPES = {
    "goto",
    "set_cookies",
    "fill",
    "click",
    "wait_selector",
    "assert_selector",
    "extract",
    "eval",
    "sleep",
    "checkpoint",
}

FIXED_ZIP_TIME = (2026, 1, 1, 0, 0, 0)


def fail(msg: str) -> None:
    print(f"[ERROR] {msg}", file=sys.stderr)
    raise SystemExit(1)


def is_valid_id(value: str) -> bool:
    return bool(isinstance(value, str) and ID_RE.match(value) and ".." not in value)


def check_safe_rel_path(plugin_dir: Path, rel: str) -> Path:
    if not rel or rel.startswith(("/", "\\")) or ".." in Path(rel).parts:
        fail(f"{plugin_dir.name}: 非法相对路径 {rel!r}")
    full = (plugin_dir / rel).resolve()
    try:
        full.relative_to(plugin_dir.resolve())
    except ValueError:
        fail(f"{plugin_dir.name}: 路径越界 {rel!r}")
    if not full.is_file():
        fail(f"{plugin_dir.name}: 入口文件不存在 {rel!r}")
    return full


def validate_inputs(ctx: str, inputs: list) -> None:
    keys = set()
    for field in inputs:
        if not isinstance(field, dict):
            fail(f"{ctx}: input 字段必须为对象")
        key = str(field.get("key", "")).strip()
        if not key:
            fail(f"{ctx}: input key 不能为空")
        if key in keys:
            fail(f"{ctx}: input key 重复: {key}")
        keys.add(key)
        ftype = field.get("type", "")
        if ftype not in VALID_INPUT_TYPES:
            fail(f"{ctx}: 不支持的 input 类型: {ftype}")


def validate_nodes(ctx: str, nodes: list) -> None:
    if not nodes:
        fail(f"{ctx}: 声明式插件/子工具至少需要 1 个节点")
    node_ids = set()
    for node in nodes:
        if not isinstance(node, dict):
            fail(f"{ctx}: node 必须为对象")
        nid = str(node.get("id", "")).strip()
        if not nid:
            fail(f"{ctx}: node id 不能为空")
        if nid in node_ids:
            fail(f"{ctx}: node id 重复: {nid}")
        node_ids.add(nid)
        ntype = node.get("type", "")
        if ntype not in VALID_NODE_TYPES:
            fail(f"{ctx}: 不支持的节点类型: {ntype}")


def validate_manifest(plugin_dir: Path, m: dict) -> None:
    pid = m.get("id", "")
    if not is_valid_id(pid):
        fail(f"{plugin_dir.name}: 无效插件 ID: {pid!r}")
    if pid != plugin_dir.name:
        fail(f"{plugin_dir.name}: 目录名必须与 manifest.id ({pid}) 一致")
    if not str(m.get("name", "")).strip():
        fail(f"{pid}: 插件名称不能为空")
    version = str(m.get("version", "")).strip()
    if not SEMVER_RE.match(version):
        fail(f"{pid}: version 必须为 x.y.z 格式: {version!r}")
    if m.get("scope", "project") not in VALID_SCOPES:
        fail(f"{pid}: scope 必须是 project 或 global")
    runtime = m.get("runtime", "declarative")
    if runtime not in VALID_RUNTIMES:
        fail(f"{pid}: runtime 无效: {runtime!r}")
    ptype = m.get("plugin_type", "workflow")
    if ptype not in VALID_TYPES:
        fail(f"{pid}: plugin_type 无效: {ptype!r}")
    category = m.get("category", "automation")
    if category not in VALID_CATEGORIES:
        fail(f"{pid}: category 无效: {category!r}")
    menus = m.get("menus", [])
    if not isinstance(menus, list):
        fail(f"{pid}: menus 必须为数组")
    for menu in menus:
        if menu.get("slot") not in VALID_MENU_SLOTS:
            fail(f"{pid}: 无效菜单槽位: {menu.get('slot')!r}")
        if not str(menu.get("label", "")).strip():
            fail(f"{pid}: 菜单标签不能为空")

    actions = m.get("actions") or []
    if not actions:
        validate_inputs(pid, m.get("inputs") or [])
        if runtime == "declarative":
            validate_nodes(pid, m.get("nodes") or [])
        else:
            check_safe_rel_path(plugin_dir, str(m.get("entry") or "").strip())
    else:
        seen = set()
        for act in actions:
            aid = str(act.get("id", "")).strip()
            if not is_valid_id(aid):
                fail(f"{pid}: 无效子工具 ID: {aid!r}")
            if aid in seen:
                fail(f"{pid}: 子工具 ID 重复: {aid}")
            seen.add(aid)
            if not str(act.get("name", "")).strip():
                fail(f"{pid}/{aid}: 子工具名称不能为空")
            arun = act.get("runtime", "declarative")
            if arun not in VALID_RUNTIMES:
                fail(f"{pid}/{aid}: 子工具 runtime 无效: {arun!r}")
            validate_inputs(f"{pid}/{aid}", act.get("inputs") or [])
            if arun == "declarative":
                validate_nodes(f"{pid}/{aid}", act.get("nodes") or [])
            else:
                check_safe_rel_path(plugin_dir, str(act.get("entry") or "").strip())


def build_deterministic_zip(plugin_dir: Path) -> bytes:
    buf = io.BytesIO()
    files = sorted(
        p for p in plugin_dir.rglob("*") if p.is_file() and not p.name.startswith(".")
    )
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for file_path in files:
            rel = file_path.relative_to(plugin_dir).as_posix()
            info = zipfile.ZipInfo(filename=rel, date_time=FIXED_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            zf.writestr(info, file_path.read_bytes())
    return buf.getvalue()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="仅校验清单与打包，不写入文件")
    args = parser.parse_args()

    if not PLUGINS_DIR.is_dir():
        fail(f"找不到插件目录: {PLUGINS_DIR}")

    plugin_dirs = sorted(p for p in PLUGINS_DIR.iterdir() if p.is_dir() and not p.name.startswith("."))
    if not plugin_dirs:
        fail("plugins/ 目录下未发现任何插件")

    entries = []
    if not args.check:
        PACKAGES_DIR.mkdir(parents=True, exist_ok=True)
        for old in PACKAGES_DIR.glob("*.avplugin"):
            old.unlink()

    for pdir in plugin_dirs:
        manifest_path = pdir / "manifest.json"
        if not manifest_path.is_file():
            fail(f"{pdir.name}: 缺少 manifest.json")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        except Exception as exc:
            fail(f"{pdir.name}: manifest.json 解析失败: {exc}")

        validate_manifest(pdir, manifest)

        pid = manifest["id"]
        version = manifest["version"].lstrip("v")
        pkg_name = f"{pid}-v{version}.avplugin"
        pkg_bytes = build_deterministic_zip(pdir)
        sha256 = hashlib.sha256(pkg_bytes).hexdigest()

        if not args.check:
            (PACKAGES_DIR / pkg_name).write_bytes(pkg_bytes)

        meta_file = pdir / "store.json"
        extra_meta = {}
        if meta_file.is_file():
            extra_meta = json.loads(meta_file.read_text(encoding="utf-8-sig"))

        actions = manifest.get("actions") or []
        mcp_cfg = manifest.get("mcp") or {}
        store_meta = manifest.get("store_meta") or {}

        entries.append(
            {
                "id": pid,
                "name": manifest["name"],
                "version": version,
                "author": manifest.get("author", "Community"),
                "description": manifest.get("description", ""),
                "icon": manifest.get("icon", "puzzle"),
                "runtime": manifest.get("runtime", "declarative"),
                "plugin_type": manifest.get("plugin_type", "workflow"),
                "category": manifest.get("category", "automation"),
                "tags": manifest.get("tags", []),
                "show_browser": bool(manifest.get("show_browser", True)),
                "actions_count": len(actions),
                "mcp_default_exposed": bool(mcp_cfg.get("exposed", False)),
                "min_manager_version": str(extra_meta.get("min_manager_version", "0.1.0")),
                "download_url": f"{RAW_BASE}/packages/{pkg_name}",
                "sha256": sha256,
                "size": len(pkg_bytes),
                "changelog": str(extra_meta.get("changelog", "初始开源发布")),
                "homepage": manifest.get("homepage") or f"https://github.com/{REPO_SLUG}/tree/main/plugins/{pid}",
                "repository": manifest.get("repository") or f"https://github.com/{REPO_SLUG}",
                "store_meta": {
                    "source": store_meta.get("source", "community"),
                    "verified": bool(store_meta.get("verified", False)),
                    "downloads": int(store_meta.get("downloads", 0)),
                    "stars": int(store_meta.get("stars", 0)),
                    "rating": float(store_meta.get("rating", 0.0)),
                    "heat_score": int(store_meta.get("heat_score", 0)),
                    "rank_tier": store_meta.get("rank_tier"),
                    "published_at": extra_meta.get("published_at") or datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                },
            }
        )
        print(f"[OK] {pid} v{version} ({len(pkg_bytes)} bytes, sha256={sha256[:12]}...)")

    registry = {
        "schema_version": 1,
        "registry_name": "AgentVeil Official & Community Registry",
        "repository": f"https://github.com/{REPO_SLUG}",
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "plugins": entries,
    }

    if not args.check:
        REGISTRY_PATH.write_text(
            json.dumps(registry, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"[DONE] Wrote {REGISTRY_PATH.name} with {len(entries)} plugins.")
    else:
        print(f"[DONE] Check passed for {len(entries)} plugins.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
