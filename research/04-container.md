# Container breakdown - SANITIZED

## FS
- workdir ~/JuiceMind/project mapped from host per-project dir
- only main.py present, mode 770
- HOME=/root, user JuiceMind uid 1000, shell bash

## Sandbox
- runner is node subrunner.cjs via bwrap --unshare-all --die-with-parent
- ro-bind system dirs, tmpfs tmp and var, proc mounted
- uid 1000 gid 1000 inside, NOPASSWD sudo provisioned
- limits seen: prlimit fsize 1GB
- messaging socket via JM_MESSAGING_SOCKET unix socket

## Notes
- Java 17 arm64, dotnet env, python shims via PYTHONPATH
- hostname JuiceMind, hosts entries for localhost
- network egress not yet tested, test with curl -I example.com from shell_runner
