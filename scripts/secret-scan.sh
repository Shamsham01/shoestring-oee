#!/bin/sh
# Scan the repository for committed secrets with Gitleaks.
#
#   scripts/secret-scan.sh              # scan every commit in the git history
#   scripts/secret-scan.sh --staged     # scan only staged changes (use before committing)
#   scripts/secret-scan.sh --self-test  # prove the scanner catches planted fake secrets
#
# Findings are always redacted: the secret value never appears in the output.
# Uses a local `gitleaks` binary if it is the pinned version, otherwise the
# pinned container image. False positives: see CONTRIBUTING.md, "Secret scanning".
set -eu

cd "$(dirname "$0")/.."
GITLEAKS_VERSION=8.30.1
GITLEAKS_IMAGE="zricethezav/gitleaks:v${GITLEAKS_VERSION}@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f"

gitleaks() {
    if command -v gitleaks >/dev/null 2>&1 && [ "$(command gitleaks version 2>/dev/null)" = "$GITLEAKS_VERSION" ]; then
        command gitleaks "$@"
    else
        docker run --rm -v "$PWD:/repo:ro" -v "${TMPDIR:-/tmp}:${TMPDIR:-/tmp}" -w /repo \
            -u "$(id -u):$(id -g)" "$GITLEAKS_IMAGE" "$@"
    fi
}

case "${1:-}" in
    "")
        gitleaks git --config .gitleaks.toml --redact --no-banner --exit-code 1 .
        ;;
    --staged)
        gitleaks git --config .gitleaks.toml --redact --no-banner --exit-code 1 --staged .
        ;;
    --self-test)
        # Plant secrets generated on the spot (never committed, never real), then
        # require that the scan fails, finds each one and does not print them.
        dir="$(mktemp -d "${TMPDIR:-/tmp}/secret-scan-selftest.XXXXXX")"
        trap 'rm -rf "$dir"' EXIT
        token="ghp_$(head -c 64 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 36)"
        printf 'GITHUB_TOKEN = "%s"\n' "$token" > "$dir/config.py"
        openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$dir/deploy_key.pem" 2>/dev/null
        # The same secrets committed to a throwaway repository, scanned the way CI scans history.
        git init -q "$dir/repo"
        cp "$dir/config.py" "$dir/deploy_key.pem" "$dir/repo/"
        git -C "$dir/repo" add . >/dev/null
        git -C "$dir/repo" -c user.name=selftest -c user.email=selftest@example.invalid \
            -c commit.gpgsign=false commit -qm "planted fake secrets"
        failed=0
        for mode in dir git; do
            target="$dir"; [ "$mode" = git ] && target="$dir/repo"
            status=0
            gitleaks "$mode" --config .gitleaks.toml --redact --no-banner --exit-code 1 \
                --report-format json --report-path "$dir/$mode.json" "$target" > "$dir/$mode.log" 2>&1 || status=$?
            rules="$(grep -o '"RuleID": *"[^"]*"' "$dir/$mode.json" | sed 's/.*: *"//; s/"$//' | sort -u | tr '\n' ' ')"
            if [ "$status" -ne 1 ]; then echo "FAIL  $mode scan exit code was $status, expected 1"; failed=1; fi
            for rule in github-pat private-key; do
                case " $rules" in *" $rule "*) echo "PASS  $mode scan detects planted $rule" ;;
                    *) echo "FAIL  $mode scan missed planted $rule (found: ${rules:-none})"; failed=1 ;; esac
            done
            if grep -q "$token" "$dir/$mode.log" "$dir/$mode.json"; then
                echo "FAIL  $mode scan output contains the secret value"; failed=1
            else
                echo "PASS  $mode scan output is redacted"
            fi
        done
        [ "$failed" -eq 0 ] || exit 1
        echo "Secret scanner self-test passed"
        ;;
    *)
        echo "Usage: $0 [--staged|--self-test]" >&2
        exit 2
        ;;
esac
