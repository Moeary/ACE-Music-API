#!/usr/bin/env bash
set -e
cd /opt/ace
umask 077
if [[ "${ACE_BOOTSTRAP:-0}" == 1 ]]; then
    exec 9>.pixi/.init.lock
    flock 9
    stamp=$(sha256sum pixi.toml pixi.lock | sha256sum | cut -d' ' -f1)
    if [[ ! -x .pixi/envs/default/bin/python || ! -f .pixi/.ready || "$(cat .pixi/.ready)" != "$stamp" ]]; then
        echo "Installing the locked CUDA runtime on this computer. Keep this volume for offline use." >&2
        pixi install --locked
        .pixi/envs/default/bin/python -c 'import torch, ace_api.gateway, transformers; assert torch.version.cuda'
        printf '%s\n' "$stamp" >.pixi/.ready
    fi
    exec 9>&-
fi
case "${1:-serve}" in
    init) echo "ACE Music https://acemusic.ai · runtime ready"; exit 0;;
    weights) shift; exec python -m ace_api.weights "$@";;
    init-token) shift; exec python -m ace_api --init-token "$@";;
    smoke) shift; exec python -m ace_api.smoke "$@";;
    serve) if [[ $# -gt 0 ]]; then shift; fi;;
    *) exec "$@";;
esac
if [[ "${ACE_BACKEND:-}" == ascend ]]; then
    root=${CANN_ROOT:-/usr/local/Ascend/cann-9.2.1}
    if [[ ! -r "$root/set_env.sh" || ! -d /usr/local/Ascend/driver/lib64 ]]; then
        echo "Provide compatible CANN and driver mounts. See docs/deploy.md." >&2
        exit 2
    fi
    source "$root/set_env.sh"
    export ASCEND_HOME_PATH="$root" ASCEND_OPP_PATH="$root/opp" ASCEND_DEVICE_ID=0
    export LD_LIBRARY_PATH="$root/lib64:$root/lib64/plugin/opskernel:$root/lib64/plugin/nnengine:$root/opp/built-in/op_impl/ai_core/tbe/op_tiling:/usr/local/Ascend/driver/lib64:/usr/local/Ascend/driver/lib64/common:/usr/local/Ascend/driver/lib64/driver${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
    export PATH="/opt/ace/.pixi/envs/default/bin:$PATH"
fi
exec python -m ace_api --host 0.0.0.0 "$@"
