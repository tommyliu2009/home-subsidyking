# home.subsidyking.tw 總首頁

仁禾管理顧問建立、維護與巡查的網站總覽。每天由 /workspace/home-portal/home_run.sh 重新檢查各站並更新燈號。

- sites.json：網站清單（人工維護：站名、簡介、類別、維護者、是否每日更新、應有的 GA）。新增或移除網站改這個檔。
- build_home.py：探索 GitHub Pages、逐站檢查、產生 index.html / status.json / robots.txt / sitemap.xml / llms.txt。
- state.json：上次的燈號與清單，用來判斷「新亮紅燈」「新增／移除」。
- 燈號：綠＝正常；黃＝小問題（資料超過 2 天未更新、憑證提醒、缺 GA／廣告、資源錯誤、回應慢、保留中）；紅＝打不開、HTTP 錯誤或 HTTPS 憑證失效。

執行：/workspace/home-portal/home_run.sh
