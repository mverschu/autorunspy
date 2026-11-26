# autorunspy
Read a Sysinternals Autoruns snapshot on Linux and open it as a table in the browser.

<img width="1390" height="698" alt="image" src="https://github.com/user-attachments/assets/e474837f-acb0-47a2-8c5a-b8a6291b0370" />

## Install

```bash
pipx install /path/to/AutoRunsPy
```

Python 3.10 or newer. Without pipx:

```bash
python3 -m autorunspy snapshot.arn
```

## Save a snapshot on Windows

In `autoruns64.exe`, use **File → Save** and choose **Autoruns Data (*.arn)**. Autoruns 14 or later.

`autorunsc.exe` CSV (`-c`) and XML (`-x`) work too.

## Review

```bash
autorunspy snapshot.arn
```

This writes `snapshot.html` in the current directory. Open that file in a browser.

Tabs are the Autoruns categories. Click a location bar to fold the entries under it. Hover a clipped cell to see the full text.

| Color | Meaning |
| --- | --- |
| Yellow | File not found |
| Pink | Not verified |
| Red | VirusTotal hit |
| Gray | Disabled |

## Other output

```bash
autorunspy snapshot.arn -o review.html
autorunspy snapshot.arn -f text
autorunspy snapshot.arn -f csv -o review.csv
autorunspy snapshot.arn -f json -o review.json
autorunspy snapshot.arn --category Logon --entries-only
autorunspy snapshot.arn --grep citrix
```

`-o -` prints to the terminal instead of a file.
