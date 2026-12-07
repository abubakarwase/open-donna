#!/usr/bin/env bash
# Download training base weights / teacher GGUF into training/weights/.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/weights"
mkdir -p "$OUT"
export PATH="${HOME}/.local/bin:${PATH}"

download_hf_dir() {
  local name="$1" repo="$2"
  local dest="$OUT/$name"
  mkdir -p "$dest"
  if [[ -d "$dest" ]] && find "$dest" -type f \( -name '*.safetensors' -o -name '*.gguf' -o -name 'config.json' \) | grep -q .; then
    echo "EXISTS $name"
    return 0
  fi
  echo "DOWNLOAD $repo → $dest"
  if ! hf download "$repo" --local-dir "$dest"; then
    local rc=$?
    echo "WARN download failed for $repo (exit $rc)"
    return "$rc"
  fi
  echo "DONE $name"
}

download_gguf() {
  local name="$1" repo="$2" file="$3"
  local dest_dir="$OUT/$name"
  local dest="$dest_dir/$file"
  mkdir -p "$dest_dir"
  if [[ -f "$dest" ]]; then
    echo "EXISTS $name/$file"
  else
    echo "DOWNLOAD $repo/$file"
    hf download "$repo" "$file" --local-dir "$dest_dir"
  fi
  shasum -a 256 "$dest" | awk -v f="$name/$file" '{print "SHA256", f, $1}'
}

download_qwen2b() {
  download_hf_dir "qwen2b" "Qwen/Qwen3.5-2B"
}

download_qwen4b() {
  download_hf_dir "qwen4b" "Qwen/Qwen3.5-4B"
}

download_functiongemma() {
  set +e
  download_hf_dir "functiongemma" "google/functiongemma-270m-it"
  local rc=$?
  set -e
  if [[ $rc -ne 0 ]]; then
    echo "ACCESS functiongemma: gated or forbidden (401/403). Request access on Hugging Face, then re-run."
    echo "Continuing without functiongemma."
  fi
  return 0
}

download_teacher() {
  download_gguf "teacher" "unsloth/Qwen3-14B-GGUF" "Qwen3-14B-Q4_K_M.gguf"
}

usage() {
  echo "Usage: $0 {qwen2b|qwen4b|functiongemma|teacher|all}"
}

target="${1:-}"
case "$target" in
  qwen2b) download_qwen2b ;;
  qwen4b) download_qwen4b ;;
  functiongemma) download_functiongemma ;;
  teacher) download_teacher ;;
  all)
    download_qwen2b
    download_qwen4b
    download_functiongemma
    download_teacher
    ;;
  *) usage; exit 2 ;;
esac

echo "DONE"
