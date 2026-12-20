# 4 Clover
Setup (once)
1. Create a PUBLIC GitHub repo and upload all these files.
2. Actions > "Update lottery data" > Run workflow. Check the log: it should say how many draws were added.
   If it says "No results collected", set RESULT_PAGES in .github/workflows/update-data.yml to the official results page URL.
3. Actions > "Build 4 Clover APK" > Run workflow > download app-debug.apk from Artifacts and install it.

After that
- Data updates by itself 3 times a day (5, 7 and 9 PM IST). The app reads the live file online, so no new APK is needed.
- After each result: the previous 10 numbers are checked (won / close / prize-free) and the next 10 are created.
- Rebuild the APK only when you change the app design.
Note: GitHub pauses scheduled jobs after 60 days of no repo activity; if that happens, run the workflow once manually.
