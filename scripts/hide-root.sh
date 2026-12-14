#!/system/bin/sh
# 在 Redroid 容器内执行，抹掉常见的 root / 工程机特征。
# 参考 Axszv/etalien-online-runner/scripts/configure-ldplayer-like-device.sh
set -x

mount -o remount,rw /system 2>/dev/null
mount -o remount,rw /vendor 2>/dev/null
mount -o remount,rw /product 2>/dev/null
mount -o remount,rw /system_ext 2>/dev/null

for f in /system/build.prop /system_ext/build.prop /product/build.prop \
         /vendor/build.prop /odm/build.prop; do
  [ -f "$f" ] || continue
  sed -i 's|^ro\.build\.tags=.*|ro.build.tags=release-keys|' "$f"
  sed -i 's|^ro\.build\.type=.*|ro.build.type=user|' "$f"
  sed -i 's|^ro\.debuggable=.*|ro.debuggable=0|' "$f"
  sed -i 's|^ro\.build\.fingerprint=.*|ro.build.fingerprint=REDMI/onyx/onyx:14/UP1A.231005.007/20260723:user/release-keys|' "$f"
  grep -q '^ro.build.tags=' "$f" || echo 'ro.build.tags=release-keys' >> "$f"
  grep -q '^ro.build.type=' "$f" || echo 'ro.build.type=user' >> "$f"
  grep -q '^ro.debuggable=' "$f" || echo 'ro.debuggable=0' >> "$f"
done

# Redroid 自带 su；改名而非删除，便于回滚
for p in /system/bin/su /system/xbin/su /sbin/su /system/app/Superuser.apk; do
  if [ -e "$p" ]; then
    mv "$p" "$p.hidden" 2>/dev/null || true
  fi
done

sync
