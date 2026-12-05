#!/bin/sh
set -eu
export PATH=/bin:/sbin:/usr/bin:/usr/sbin
mount -t proc proc /proc
mount -t sysfs sys /sys
mount -t devtmpfs dev /dev
test "$(ls -A /sys/class/net)" = lo
adduser -D -H -s /bin/sh mediaworker
printf '%s\n' /packages/main /packages/community > /offline-repositories
if apk --no-network --repositories-file /offline-repositories add python3 py3-pillow blender ffmpeg >/apk.log 2>&1; then
    scratch=$(/usr/bin/python3 -I -S -B -c 'import json; d=json.load(open("/job/request.json")); n=d["scratch_bytes"]; assert type(n) is int and 4096 <= n <= 5*1024**3 and n%4096==0; print(n)')
    mkdir -m 700 /scratch
    mount -t tmpfs -o "size=$scratch,nosuid,nodev,noexec" tmpfs /scratch
    chmod 700 /scratch
    chown mediaworker /scratch
    su -s /bin/sh mediaworker -c 'python3 -B -E -s /guest_stage.py' || echo MEDIA_STAGE_FAILED
else
    echo MEDIA_PACKAGE_VERIFICATION_FAILED
fi
echo F7_ISOLATED_STAGE_COMPLETE
while :; do sleep 1; done
