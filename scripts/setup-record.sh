#!/usr/bin/env bash
# The host-wide timing record of session setup and the detached jobs it starts: the one
# code that resolves its path, rotates it and formats a line. Sourced, never executed, by
# `scripts/session-setup.sh`, by `scripts/host-sweep.sh`'s detached job, and by
# `scripts/repos-bootstrap.sh`'s detached per-checkout job. docs/host-setup.md, "The
# timing record", is its one prose statement and how to read a slow start from it.
#
# No writer keeps the record open — every line is its own open-append-close, far below
# `PIPE_BUF` — so a line written after a rotation lands in the new file and concurrent
# lines stay whole. Every function returns 0, so no caller's steps, state or exit status
# depend on the record.
#
# llmlint: ignore-file[robust_shell] Sourced, never executed, into a session-startup
# installer that deliberately runs without `set -e` and into two detached jobs that run
# with it, so `set -euo pipefail` here would reach into each caller's options; every
# function checks its own failures and reports the one that matters, an unwritable record,
# itself.
#
# shellcheck shell=bash

# shellcheck source=scripts/preserved-log.sh
. "$(dirname -- "${BASH_SOURCE[0]}")/preserved-log.sh"

#: The size at or over which a writer's first line rotates the record, in bytes; the
#: environment overrides it so a journey can cross it without writing megabytes.
SETUP_RECORD_CAP_BYTES=${ORCHESTRATOR_SETUP_RECORD_CAP_BYTES:-4194304}
# At most 15 digits, so the cap stays inside bash's 64-bit arithmetic.
[[ $SETUP_RECORD_CAP_BYTES =~ ^[1-9][0-9]{0,14}$ ]] || SETUP_RECORD_CAP_BYTES=4194304
#: The longest line written, newline included: far below `PIPE_BUF`, so an append is atomic.
readonly SETUP_RECORD_LINE_BYTES=512
#: The session setup that started a detached job, exported by setup so its jobs' first
#: lines name it as `parent=`.
readonly SETUP_RECORD_PARENT_VARIABLE=ORCHESTRATOR_SETUP_RECORD_PARENT

SETUP_RECORD_ROOT=""
SETUP_RECORD_PATH=""
SETUP_RECORD_PREFIX=""
SETUP_RECORD_WHO=""
SETUP_RECORD_ACTIVE=0
SETUP_RECORD_SAID=0
SETUP_RECORD_SLOWEST="-"
SETUP_RECORD_SLOWEST_US=-1

# `$EPOCHREALTIME` as whole microseconds, into `REPLY`: digits only, whichever decimal
# mark the locale gives it.
setup_record_now_us() { REPLY=${EPOCHREALTIME//[!0-9]/}; }

# Microseconds `$1` as `<s>.<ms>` seconds, into `REPLY`.
setup_record_seconds() {
    printf -v REPLY '%d.%03d' "$(($1 / 1000000))" "$((($1 % 1000000) / 1000))"
}

# Microseconds since the epoch `$1` as a UTC ISO-8601 time with milliseconds, into
# `REPLY`, from bash's own `printf`, so a stamp spawns no process.
setup_record_stamp() {
    local whole
    TZ=UTC0 printf -v whole '%(%Y-%m-%dT%H:%M:%S)T' "$(($1 / 1000000))"
    printf -v REPLY '%s.%03dZ' "$whole" "$((($1 % 1000000) / 1000))"
}

# The one stderr line a writer prints about its record, `$1` what happened and the rest
# why and how to repair it; any later one is not printed.
setup_record_say() {
    ((SETUP_RECORD_SAID)) && return 0
    SETUP_RECORD_SAID=1
    printf '%s: timing record %s: %s; carrying on\n' "$SETUP_RECORD_WHO" "$1" "$2" >&2
}

# A record that cannot be written: said once, and no line is tried after it.
setup_record_fail() {
    SETUP_RECORD_ACTIVE=0
    setup_record_say "not written" "$1"
}

# Opens this writer's record: `$1` the name its stderr line carries, `$2` its `entry`, `$3`
# its `session`, `$4` its `checkout`. Resolves the path, creates its directory, and makes
# the size check and any rotation every writer makes before its first line. Writes nothing.
setup_record_open() {
    SETUP_RECORD_WHO=$1
    local entry=$2 session=$3 checkout=$4 root dir
    # Refused by name rather than resolved against whichever directory the writer stood
    # in, as `scripts/host-sweep.sh` and `scripts/repos-bootstrap.sh` refuse it.
    root=${XDG_CACHE_HOME:-${HOME:-}/.cache}
    if [[ $root != /* ]]; then
        setup_record_fail "the cache home '$root' is relative; export XDG_CACHE_HOME as an absolute path, or unset it beside an absolute HOME"
        return 0
    fi
    SETUP_RECORD_ROOT="$root/ai-orchestrator"
    dir="$SETUP_RECORD_ROOT/session-setup"
    SETUP_RECORD_PATH="$dir/timing.log"
    if [[ ! -d $dir ]] && ! mkdir -p -- "$dir" 2>/dev/null; then
        setup_record_fail "cannot create $dir; make it a directory this user can write"
        return 0
    fi
    SETUP_RECORD_PREFIX="pid=$$ entry=$entry session=$session checkout=$checkout"
    SETUP_RECORD_ACTIVE=1
    setup_record_rotate "$dir"
}

# Moves a record at or over the cap to `timing.log.1`, replacing an older one, holding a
# non-blocking `flock` on `timing.lock` and re-checking the size under it. A writer that
# finds the lock held leaves the rotation to the writer holding it; one that cannot open
# or take the lock, or move the record, says so once and appends to the record as it is.
setup_record_rotate() {
    local dir=$1 size fd status=0
    size=$(stat -c %s -- "$SETUP_RECORD_PATH" 2>/dev/null) || return 0
    ((size >= SETUP_RECORD_CAP_BYTES)) || return 0
    if ! { exec {fd}>>"$dir/timing.lock"; } 2>/dev/null; then
        setup_record_say "not rotated" "cannot open $dir/timing.lock, so $SETUP_RECORD_PATH grows past its cap; make the lock a file this user can write"
        return 0
    fi
    # `-E` gives contention a status of its own, so only another holder is silent.
    flock -n -E 75 "$fd" 2>/dev/null || status=$?
    if ((status == 0)); then
        size=$(stat -c %s -- "$SETUP_RECORD_PATH" 2>/dev/null) || size=0
        if ((size >= SETUP_RECORD_CAP_BYTES)) \
            && ! mv -f -T -- "$SETUP_RECORD_PATH" "$SETUP_RECORD_PATH.1" 2>/dev/null; then
            setup_record_say "not rotated" "cannot replace $SETUP_RECORD_PATH.1, so $SETUP_RECORD_PATH grows past its cap; make it a file this user can replace, or remove it"
        fi
    elif ((status != 75)); then
        # llmlint: ignore[changed_behavior_has_e2e] Only a `flock` that fails without contention reaches here, and no journey can produce one without doubling `flock`, which this repository's journeys never double; contention and success are both driven for real.
        setup_record_say "not rotated" "flock failed on $dir/timing.lock with exit $status, so $SETUP_RECORD_PATH grows past its cap; repair util-linux's flock on this host"
    fi
    exec {fd}>&-
}

# Appends one line: the shared fields, then `event=` and the words given. Control
# characters become spaces and the line is cut to `SETUP_RECORD_LINE_BYTES`, so every line
# is one whole line however odd the text it carries.
setup_record_line() {
    ((SETUP_RECORD_ACTIVE)) || return 0
    local LC_ALL=C line
    setup_record_now_us
    setup_record_stamp "$REPLY"
    line="$REPLY $SETUP_RECORD_PREFIX event=$*"
    line=${line//[[:cntrl:]]/ }
    line=${line:0:SETUP_RECORD_LINE_BYTES-1}
    # `2>/dev/null` precedes the append so a failed open is this function's own line
    # rather than the shell's.
    if ! printf '%s\n' "$line" 2>/dev/null >>"$SETUP_RECORD_PATH"; then
        setup_record_fail "cannot append to $SETUP_RECORD_PATH; make it a file this user can write"
    fi
    return 0
}

# One `event=step` line: `$1` the step, `$2` and `$3` its start and end in microseconds,
# `$4` its exit status or `skipped`. Keeps the slowest step for the `end` line.
setup_record_step() {
    local name=$1 started=$2 ended=$3 status=$4 stamp
    setup_record_stamp "$started"
    stamp=$REPLY
    setup_record_seconds "$((ended - started))"
    setup_record_line "step step=$name started=$stamp seconds=$REPLY status=$status"
    if ((ended - started > SETUP_RECORD_SLOWEST_US)); then
        # shellcheck disable=SC2034 # read by session setup's `end` and `slow start` lines
        SETUP_RECORD_SLOWEST=$name
        SETUP_RECORD_SLOWEST_US=$((ended - started))
    fi
}

# One `event=found` line per line of `$2`, redacted, for the step `$1`.
setup_record_found() {
    local step=$1 text=$2 line
    ((SETUP_RECORD_ACTIVE)) && [[ -n $text ]] || return 0
    while IFS= read -r line; do
        setup_record_line "found step=$step line=$line"
    done < <(redact_secrets <<<"$text")
}

# The detached jobs alive now, as `live=`'s comma-separated value into `REPLY`, `-` for
# none: the host sweep from its `holder`, and each sibling bootstrap from its `state` and
# `checkout`, under the cache home `setup_record_open` validated, so `-` when it refused
# one. Read with `read` and tested with `/proc`, so it spawns no process.
setup_record_live() {
    local root=$SETUP_RECORD_ROOT key value pid status memo checkout live=()
    REPLY="-"
    [[ -n $root ]] || return 0
    pid=""
    if [[ -r $root/sweep/holder ]]; then
        while read -r key value; do
            [[ $key != pid ]] || pid=$value
        done <"$root/sweep/holder"
    fi
    if [[ $pid =~ ^[1-9][0-9]*$ && -d /proc/$pid ]]; then
        live+=("host-sweep:$pid")
    fi
    for memo in "$root"/repos-bootstrap/*/; do
        [[ -r $memo/state ]] || continue
        pid="" status="" checkout="-"
        while read -r key value; do
            case $key in
                pid) pid=$value ;;
                status) status=$value ;;
            esac
        done <"$memo/state"
        [[ $status == running && $pid =~ ^[1-9][0-9]*$ && -d /proc/$pid ]] || continue
        [[ ! -r $memo/checkout ]] || IFS= read -r checkout <"$memo/checkout"
        live+=("repos-bootstrap:$checkout:$pid")
    done
    local IFS=,
    REPLY=${live[*]:--}
}

# A detached job's `job-start` line, opening its record: `$1` the name its stderr line
# carries, `$2` its `entry`, `$3` its `checkout`. The job's own start time is kept for its
# `job-end`.
setup_record_job_start() {
    local parent=${!SETUP_RECORD_PARENT_VARIABLE:-}
    [[ $parent =~ ^[1-9][0-9]*$ ]] || parent="-"
    setup_record_now_us
    SETUP_RECORD_JOB_STARTED_US=$REPLY
    setup_record_open "$1" "$2" - "$3"
    setup_record_line "job-start parent=$parent"
}

# The job's `job-end` line: `$1` the exit status it records as its ending.
setup_record_job_end() {
    setup_record_now_us
    setup_record_seconds "$((REPLY - ${SETUP_RECORD_JOB_STARTED_US:-$REPLY}))"
    setup_record_line "job-end seconds=$REPLY exit=$1"
}
