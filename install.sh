#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
WITH_OCR=0
USE_MIRROR=0
TARGETS=""

usage() {
  cat <<'EOF'
Usage: ./install.sh [options]

Options:
  --ocr               Also install rapidocr-onnxruntime for higher-accuracy local Chinese OCR
  --mirror            Use Tsinghua PyPI mirror (faster in mainland China)
  --target <list>     Install SKILL.md into agent skill dirs:
                      claude, codex, agy, cursor, agents, all (comma-separated)
  -h, --help          Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --ocr) WITH_OCR=1; shift ;;
    --mirror) USE_MIRROR=1; shift ;;
    --target) TARGETS="${2:-}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage; exit 1 ;;
  esac
done

echo "[1/3] Setting up Python environment in ${ROOT}/.venv ..."
EXTRA=""
[[ $WITH_OCR -eq 1 ]] && EXTRA="[ocr]"

INDEX_ARGS=()
if [[ $USE_MIRROR -eq 1 ]]; then
  INDEX_ARGS=(-i "https://pypi.tuna.tsinghua.edu.cn/simple")
fi

if command -v uv >/dev/null 2>&1; then
  [[ -d "${ROOT}/.venv" ]] || uv venv --python 3.12 "${ROOT}/.venv" || uv venv "${ROOT}/.venv"
  uv pip install --python "${ROOT}/.venv/bin/python" "${INDEX_ARGS[@]}" -e "${ROOT}${EXTRA}"
else
  [[ -d "${ROOT}/.venv" ]] || python3 -m venv "${ROOT}/.venv"
  "${ROOT}/.venv/bin/pip" install --upgrade pip "${INDEX_ARGS[@]}"
  "${ROOT}/.venv/bin/pip" install "${INDEX_ARGS[@]}" -e "${ROOT}${EXTRA}"
fi

echo "[2/3] Linking CLI binaries into ~/.local/bin ..."
mkdir -p "${HOME}/.local/bin"
ln -sf "${ROOT}/.venv/bin/zotero-bridge" "${HOME}/.local/bin/zotero-bridge"
ln -sf "${ROOT}/.venv/bin/zotero-bridge-mcp" "${HOME}/.local/bin/zotero-bridge-mcp"

install_skill_to() {
  local dest="$1"
  mkdir -p "$(dirname "$dest")"
  rm -rf "$dest"
  ln -s "${ROOT}/skills/cn-literature-bridge" "$dest"
  echo "  -> Linked skill: $dest"
}

if [[ -n "$TARGETS" ]]; then
  echo "[3/3] Installing Agent Skill (cn-literature-bridge) ..."
  IFS=',' read -ra LIST <<< "$TARGETS"
  for t in "${LIST[@]}"; do
    case "$t" in
      claude) install_skill_to "${HOME}/.claude/skills/cn-literature-bridge" ;;
      codex)  install_skill_to "${HOME}/.codex/skills/cn-literature-bridge" ;;
      agy)    install_skill_to "${HOME}/.gemini/config/skills/cn-literature-bridge" ;;
      cursor) install_skill_to "${HOME}/.cursor/skills/cn-literature-bridge" ;;
      agents) install_skill_to "${HOME}/.agents/skills/cn-literature-bridge" ;;
      all)
        install_skill_to "${HOME}/.agents/skills/cn-literature-bridge"
        [[ -d "${HOME}/.claude" ]] && install_skill_to "${HOME}/.claude/skills/cn-literature-bridge"
        [[ -d "${HOME}/.codex" ]] && install_skill_to "${HOME}/.codex/skills/cn-literature-bridge"
        [[ -d "${HOME}/.gemini/config" ]] && install_skill_to "${HOME}/.gemini/config/skills/cn-literature-bridge"
        [[ -d "${HOME}/.cursor" ]] && install_skill_to "${HOME}/.cursor/skills/cn-literature-bridge"
        ;;
      *) echo "Unknown target: $t" >&2 ;;
    esac
  done
else
  echo "[3/3] Skipped skill symlinks (pass --target all|claude|codex|agy|cursor|agents to install)."
fi

echo ""
echo "Done! Next steps:"
echo "  1. Ensure ~/.local/bin is in your PATH"
echo "  2. Run: zotero-bridge doctor"
echo "  3. Add zotero-bridge-mcp to your agent's MCP config (see configs/)"
