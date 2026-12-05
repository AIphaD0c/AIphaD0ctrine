#!/bin/bash
# Run with /bin/bash. Keep the output private.
set -u
export LC_ALL=C

if [[ $(/usr/bin/uname -s) != Darwin ]]; then
    printf 'macOS is required.\n' >&2
    exit 1
fi

printf '\n== Host ==\n'
/usr/bin/sw_vers
/usr/bin/uname -m
for key in hw.model machdep.cpu.brand_string hw.physicalcpu hw.logicalcpu \
    hw.perflevel0.name hw.perflevel0.physicalcpu hw.perflevel1.name \
    hw.perflevel1.physicalcpu hw.memsize kern.hv_vmm_present; do
    /usr/sbin/sysctl "$key" 2>/dev/null || printf '%s: unavailable\n' "$key"
done
printf 'GPU cores: '
/usr/sbin/system_profiler -json SPDisplaysDataType |
    /usr/bin/plutil -extract SPDisplaysDataType.0.sppci_cores raw -o - - 2>/dev/null ||
    printf 'unavailable\n'

printf '\n== Storage (KiB) ==\n'
/bin/df -k / /System/Volumes/Data .
/usr/sbin/diskutil info / | /usr/bin/awk '/Container Total Space|Container Free Space/'

printf '\n== Command availability ==\n'
for tool in python3 blender ffmpeg ffprobe git gh brew node npm xcodebuild xcrun; do
    path=$(type -P "$tool") || path=
    if [[ -z "$path" ]]; then
        for directory in /opt/homebrew/bin /usr/local/bin /usr/bin; do
            if [[ -x "$directory/$tool" ]]; then
                path="$directory/$tool"
                break
            fi
        done
    fi
    if [[ -z "$path" ]]; then
        printf '%s: undiscovered\n' "$tool"
        continue
    fi
    printf '%s: found\n' "$tool"
    case "$tool" in
        python3|git)
            if [[ "$path" == /usr/bin/* ]] && ! /usr/bin/xcode-select -p >/dev/null 2>&1; then
                printf 'Version unavailable without selected developer tools\n'
            elif [[ "$tool" == python3 ]]; then
                "$path" -I -S -B --version
            else
                "$path" --version
            fi
            ;;
        ffmpeg|ffprobe) "$path" -version 2>/dev/null | /usr/bin/sed -n '1p' ;;
    esac
done
if /usr/bin/xcode-select -p >/dev/null 2>&1; then
    for tool in swift metal; do
        if /usr/bin/xcrun --find "$tool" >/dev/null 2>&1; then
            printf '%s: found via xcrun\n' "$tool"
        else
            printf '%s: unavailable via xcrun\n' "$tool"
        fi
    done
fi

printf '\n== Application bundle versions ==\n'
shopt -s nullglob
for root in /Applications ~/Applications; do
    for bundle in "$root"/Blender*.app "$root"/Final\ Cut\ Pro.app; do
        printf '%s: ' "$(/usr/bin/basename "$bundle")"
        /usr/bin/plutil -extract CFBundleShortVersionString raw -o - \
            "$bundle/Contents/Info.plist" 2>/dev/null || printf 'version unavailable\n'
    done
done

printf '\n== Selected working directory ==\n'
if /usr/bin/xcode-select -p >/dev/null 2>&1; then
    /usr/bin/git --no-optional-locks rev-parse --short HEAD 2>/dev/null ||
        printf 'No working checkout with a resolvable HEAD here\n'
else
    printf 'Checkout check unavailable without selected developer tools\n'
fi
