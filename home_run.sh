#!/usr/bin/env bash
# home_run.sh —— home.subsidyking.tw 總首頁每日維護
# 1) 先同步遠端 2) 重新探索 GitHub Pages 網站並逐站檢查（HTTP、憑證、更新日期、GA、廣告、資源）
# 3) 重新產生首頁與燈號、問題說明 4) 有變動才 commit 並 push（一般 push，不強制）
# 輸出 NOTIFY 行：新網站、消失網站、新亮紅燈的網站。成功結束碼 0。
set -uo pipefail
export PATH=$PATH:/usr/local/bin
cd /workspace/home-portal || exit 1
exec 9>/tmp/home_portal.lock
flock -n 9 || { echo "另一個 home_run.sh 正在執行，略過"; exit 0; }
git pull -q --rebase origin main 2>/dev/null || echo "WARN git pull 失敗或尚無遠端"
python3 build_home.py "$@"
rc=$?
[ $rc -eq 0 ] || { echo "ERROR build_home.py 結束碼 $rc"; exit $rc; }
git add -A
if git diff --cached --quiet; then
  echo "沒有變動，不提交"
else
  git commit -q -m "總首頁每日更新 $(date '+%Y-%m-%d %H:%M')" && git push -q origin main && echo "已提交並推送" || { echo "ERROR 提交或推送失敗"; exit 1; }
fi
exit 0
