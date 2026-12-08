#!/bin/bash
# רץ כל 5 דקות (nosh-fn-update.timer): מושך קוד מגיטהאב, ואם משהו בתיקיית fnserver השתנה - מפעיל מחדש את השרת
cd /opt/nosh-ops || exit 0
git() { command git -c safe.directory=/opt/nosh-ops "$@"; }
before=$(git rev-parse HEAD:fnserver 2>/dev/null)
git pull -q --ff-only 2>/dev/null || { git fetch -q --depth 1 origin main && git reset -q --hard origin/main; }
after=$(git rev-parse HEAD:fnserver 2>/dev/null)
[ "$before" != "$after" ] && systemctl restart nosh-fn && echo "nosh-fn restarted ($after)"
exit 0
