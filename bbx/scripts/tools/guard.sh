#!/usr/bin/env bash
# Secret guard: bb guard install|uninstall|scan
set -u
CMD="${1:-scan}"
HOOK_PATH=".git/hooks/pre-commit"

if [ "$CMD" = "install" ]; then
  if [ ! -d ".git/hooks" ]; then
    echo "Not a git repository." >&2
    exit 1
  fi
  if [ -f "$HOOK_PATH" ] && ! grep -q "bb guard" "$HOOK_PATH" 2>/dev/null; then
    cp "$HOOK_PATH" "${HOOK_PATH}.pre-bb-backup"
  fi
  cat > "$HOOK_PATH" <<'EOF'
#!/usr/bin/env bash
bb guard scan --staged
EOF
  chmod +x "$HOOK_PATH"
  echo "Installed bb guard pre-commit hook."
  exit 0
fi

if [ "$CMD" = "uninstall" ]; then
  if [ -f "${HOOK_PATH}.pre-bb-backup" ]; then
    mv "${HOOK_PATH}.pre-bb-backup" "$HOOK_PATH"
  else
    rm -f "$HOOK_PATH"
  fi
  echo "Uninstalled bb guard pre-commit hook."
  exit 0
fi

# Scan staged diff
DIFF_OUT="$(git diff --cached -U0 2>/dev/null || true)"
if printf '%s\n' "$DIFF_OUT" | grep -E -q '(AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9\-_]{20,}|BEGIN (RSA |EC )?PRIVATE KEY)'; then
  echo "bb guard: BLOCKED — potential secret detected in staged changes." >&2
  echo "Review staged diff and remove the secret, or bypass with --no-verify." >&2
  exit 1
fi
echo "bb guard: no secrets detected."
exit 0
