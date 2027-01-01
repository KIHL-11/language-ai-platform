#!/usr/bin/env bash
# DEP-03 regression tests for lap-prepare-media and lap-check-media on real
# loop-device ext4 filesystems. Root only, throwaway host (creates user lap and
# loop devices); all paths are temporary - /etc/fstab and /srv/media are never
# touched. Never touches AWS.
#
#   sudo test-media-volume.sh
set -uo pipefail
[ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 2; }
bin="$(cd "$(dirname "$0")/../host/bin" && pwd)"
pass=0; fail=0; failures=()
ok() { pass=$((pass + 1)); echo "PASS  $*"; }
bad() { fail=$((fail + 1)); failures+=("$*"); echo "FAIL  $*"; }
expect_ok() { local n="$1"; shift; if "$@" >/dev/null 2>"$work/err"; then ok "$n"; else bad "$n: $(tail -1 "$work/err")"; fi; }
expect_refused() { local n="$1" pat="$2"; shift 2
  if "$@" >/dev/null 2>"$work/err"; then bad "$n: was accepted"
  elif grep -qE "$pat" "$work/err"; then ok "$n"
  else bad "$n: refused for another reason: $(tail -1 "$work/err")"; fi; }

# Same account as cloud-init and validate-deployment.sh (home /var/lib/language-ai).
id lap >/dev/null 2>&1 || useradd --system --home-dir /var/lib/language-ai --no-create-home --shell /usr/sbin/nologin lap
work="$(mktemp -d)"; chmod 0755 "$work"
loops=()
cleanup() {
  for m in $(awk -v w="$work" 'index($2, w) == 1 {print $2}' /proc/mounts | sort -r); do umount "$m" 2>/dev/null || umount -l "$m"; done
  for l in "${loops[@]}"; do losetup -d "$l" 2>/dev/null; done
  rm -rf "$work"
}
trap cleanup EXIT
# Sets $DEV (not echoed: a command substitution would lose the loops+= below).
newdev() { truncate -s "${2:-64M}" "$work/$1.img"; DEV="$(losetup -f --show "$work/$1.img")"; loops+=("$DEV"); }
# Stable device names, like /dev/disk/by-id/nvme-Amazon_Elastic_Block_Store_vol...
link() { ln -sfn "$2" "$work/dev-$1"; echo "$work/dev-$1"; }

export LAP_MEDIA_ROOT="$work/srv-media" LAP_MEDIA_ENV_FILE="$work/etc/media.env" LAP_FSTAB="$work/fstab" \
       LAP_INSTANCE_ENV_FILE="$work/etc/instance.env" LAP_MEDIA_WAIT_SECONDS=2
mkdir -p "$work/etc"; printf 'LAP_ENV=staging\n' > "$LAP_INSTANCE_ENV_FILE"
printf '# test fstab\nUUID=root / ext4 defaults 0 1\nUUID=stale %s ext4 defaults,nofail 0 2\n' "$LAP_MEDIA_ROOT" > "$LAP_FSTAB"
mnt="$LAP_MEDIA_ROOT"
prep() { "$bin/lap-prepare-media" "$@"; }
check() { "$bin/lap-check-media"; }
uuid_of() { blkid -p -s UUID -o value "$(readlink -f "$1")"; }

# 1. first boot: blank device -> ext4 lapmedia, marker, recorded identity
newdev a; d1="$(link a "$DEV")"
expect_ok "blank volume is formatted on first preparation" prep "$d1" staging
expect_ok "check accepts the prepared volume" check
u1="$(uuid_of "$d1")"
[ "$(sed -n 's/^LAP_MEDIA_FS_UUID=//p' "$LAP_MEDIA_ENV_FILE")" = "$u1" ] && ok "media.env records the filesystem UUID" || bad "media.env records the filesystem UUID"
[ "$(grep -c " $mnt " "$LAP_FSTAB")" = 1 ] && grep -q "^UUID=$u1 $mnt ext4 .*nofail.*x-systemd.device-timeout=" "$LAP_FSTAB" && grep -q '^UUID=root / ' "$LAP_FSTAB" \
  && ok "fstab: exactly one media line, by UUID, stale line replaced, other lines kept" || bad "fstab media line"
[ "$(stat -c '%U %a' "$mnt")" = "lap 750" ] && ok "mounted media root is lap 0750" || bad "mounted media root is lap 0750"
runuser -u lap -- sh -c "echo keep > '$mnt/sentinel'" && ok "service user can write to the media volume" || bad "service user can write to the media volume"

# 2. reboot / re-run: existing filesystem is never formatted
umount "$mnt"
[ "$(stat -c '%U %a' "$mnt")" = "root 0" ] && ok "empty mount point on the root disk is root 0000" || bad "empty mount point is root 0000 ($(stat -c '%U %a' "$mnt"))"
expect_refused "check refuses an unmounted media root" "not mounted" check
if runuser -u lap -- touch "$mnt/x" 2>/dev/null; then bad "service user cannot write to the root disk when the volume is absent"; else ok "service user cannot write to the root disk when the volume is absent"; fi
expect_ok "re-preparation mounts the existing volume" prep "$d1" staging
[ "$(cat "$mnt/sentinel" 2>/dev/null)" = keep ] && [ "$(uuid_of "$d1")" = "$u1" ] && ok "existing media survives (not reformatted, same UUID)" || bad "existing media survives"
expect_ok "check accepts after re-preparation" check

# 3. read-only mount
mount -o remount,ro "$mnt"
expect_refused "check refuses a read-only media mount" "read-write" check
mount -o remount,rw "$mnt"

# 4. wrong volume mounted at the media root (another lapmedia filesystem)
umount "$mnt"
newdev b; d2="$(link b "$DEV")"; mkfs.ext4 -q -L lapmedia "$(readlink -f "$d2")"
mount "$(readlink -f "$d2")" "$mnt"; printf 'env=staging\n' > "$mnt/.lap-media"
expect_refused "check refuses a different volume mounted at the media root" "mounted from|wrong volume" check
umount "$mnt"

# 5. the recorded device now holds a different filesystem (volume swapped behind the same name)
ln -sfn "$(readlink -f "$d2")" "$d1"
expect_refused "prepare refuses a different filesystem behind the recorded device" "expects $u1" prep "$d1" staging
mount "$(readlink -f "$d1")" "$mnt"
expect_refused "check refuses a filesystem UUID other than the recorded one" "wrong volume" check
umount "$mnt"

# 6. blank device on a host that already had media: never formatted
newdev c; d3="$(link c "$DEV")"
expect_refused "prepare refuses a blank volume on a host that recorded media" "blank but this host recorded" prep "$d3" staging
blkid -p "$(readlink -f "$d3")" >/dev/null 2>&1 && bad "blank volume stays blank" || ok "blank volume stays blank (no mkfs)"

# 7. foreign filesystem with data: never formatted
rm -f "$LAP_MEDIA_ENV_FILE"
newdev d; d4="$(link d "$DEV")"; mkfs.ext4 -q -L otherdata "$(readlink -f "$d4")"
u4="$(uuid_of "$d4")"
expect_refused "prepare refuses an ext4 volume without the lapmedia label" "labelled 'otherdata'" prep "$d4" staging
[ "$(uuid_of "$d4")" = "$u4" ] && ok "foreign filesystem untouched (same UUID)" || bad "foreign filesystem untouched"
newdev e; d5="$(link e "$DEV")"; printf 'not a filesystem but data' | dd of="$(readlink -f "$d5")" bs=1 seek=0 conv=notrunc status=none
mkswap -q -L lapmedia "$(readlink -f "$d5")" >/dev/null
expect_refused "prepare refuses a volume holding another signature" "not ext4" prep "$d5" staging

# 8. volume of the other environment (e.g. a production snapshot attached to staging)
cp --sparse=always "$work/a.img" "$work/prod.img"
lp="$(losetup -f --show "$work/prod.img")"; loops+=("$lp")
tune2fs -U random "$lp" >/dev/null 2>&1 || true
mount "$lp" "$mnt"; chmod 0644 "$mnt/.lap-media"; printf 'env=production\n' > "$mnt/.lap-media"; umount "$mnt"
dp="$(link p "$lp")"
expect_refused "prepare refuses a media volume of another environment" "belongs to environment 'production'" prep "$dp" staging
mountpoint -q "$mnt" && bad "refused volume left mounted" || ok "refused volume is unmounted again"

# 9. snapshot restore: new device, same filesystem UUID, same environment -> accepted, data kept
printf 'LAP_MEDIA_DEVICE=%s\nLAP_MEDIA_FS_UUID=%s\n' "$d1" "$u1" > "$LAP_MEDIA_ENV_FILE"
cp --sparse=always "$work/a.img" "$work/restored.img"
lr="$(losetup -f --show "$work/restored.img")"; loops+=("$lr")
dr="$(link r "$lr")"
expect_ok "restored snapshot (same UUID, new device) is accepted" prep "$dr" staging
[ "$(cat "$mnt/sentinel" 2>/dev/null)" = keep ] && ok "restored media content intact" || bad "restored media content intact"
grep -qx "LAP_MEDIA_DEVICE=$dr" "$LAP_MEDIA_ENV_FILE" && ok "media.env follows the restored device" || bad "media.env follows the restored device"
expect_ok "check accepts the restored volume" check

# 10. marker of another environment on the mounted recorded volume
printf 'LAP_ENV=production\n' > "$LAP_INSTANCE_ENV_FILE"
expect_refused "check refuses when the marker names another environment" "marker does not name" check
printf 'LAP_ENV=staging\n' > "$LAP_INSTANCE_ENV_FILE"

# 11. device detached (its stable name disappears, like a detached EBS by-id link)
umount "$mnt"; losetup -d "$lr"; rm -f "$dr"
expect_refused "prepare refuses when the device is not attached" "not attached" prep "$dr" staging
mount "$work/restored.img" "$mnt" -o loop
expect_refused "check refuses when the recorded device is gone" "not present" check
umount "$mnt"
rm -f "$LAP_MEDIA_ENV_FILE"
expect_refused "check refuses without a recorded identity" "never prepared" check

echo
echo "test-media-volume ($(uname -m)): $pass passed, $fail failed"
[ "$fail" -eq 0 ] || { printf '  - %s\n' "${failures[@]}"; exit 1; }
