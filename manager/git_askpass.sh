#!/bin/sh
# Git askpass helper for the Frappe Multibench.
#
# Credentials arrive through the child process environment, never through argv,
# so they cannot leak into job logs or /proc/<pid>/cmdline. The expected host is
# pinned so a redirect to another server cannot harvest the token.
prompt=${1:-}
host=${FM_GIT_HOST:-}
if [ -z "$host" ]; then
    exit 1
fi
# Match only a URL host boundary: ://host, ://user@host, git@host. A host such
# as "github.com.evil.example" must not match "github.com".
case "$prompt" in
    *"://$host/"*|*"://$host'"*|*"://$host"|\
    *"@$host/"*|*"@$host'"*|*"@$host:"*)
        ;;
    *)
        exit 1
        ;;
esac
case "$prompt" in
    *[Uu]sername*) printf '%s\n' "${FM_GIT_USERNAME:-}" ;;
    *)             printf '%s\n' "${FM_GIT_PASSWORD:-}" ;;
esac
