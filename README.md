# Stop fixing config files by hand

Drop a file in, get the answer back. Tools I built for construction project configuration, with [Claude Code](https://claude.com/claude-code). **Try them in your browser with made-up data, nothing to install.**

### Activity Order Fixer
Shuffled activity list in, correctly ordered file out. **[▶ Run the demo](https://tamirleven.github.io/tools/activity-order-fixer.html?demo)**

[![Activity Order Fixer](docs/activity-order-fixer.png)](https://tamirleven.github.io/tools/activity-order-fixer.html?demo)

### F62 Project Checker
Catches badly formed names and suggests the fix. **[▶ Run the demo](https://tamirleven.github.io/tools/f62-project-checker.html?demo)**

[![F62 Project Checker](docs/f62-project-checker.png)](https://tamirleven.github.io/tools/f62-project-checker.html?demo)

### MCS Link Namer
Names new model links straight from the report. **[▶ Run the demo](https://tamirleven.github.io/tools/mcs-link-namer.html?demo)**

[![MCS Link Namer](docs/mcs-link-namer.png)](https://tamirleven.github.io/tools/mcs-link-namer.html?demo)

## Tools

| Tool | What it does | Run it without installing anything |
|---|---|---|
| **Activity Order Fixer** | Sorts activity groups alphabetically and keeps each group's activities together. Changes order only, never values. | `Activity Order Fixer.html` |
| **F62 Project Checker** | Validates Element and Activity names against the F62 naming rules (Hebrew interface). | `F62 Project Checker.html` |
| **MCS Link Namer** | After a model update, names new links using the project's MCS HTML reports. | `MCS Link Namer.html` |
| **Name Classification Groups** | Renames classification groups after the model files their document IDs point to. | `Name Classification Groups.bat` (Windows) |

The HTML tools are single files: download one and open it in a browser. You can also [use them online](https://tamirleven.github.io/).

## Design

- **Two ways to use each tool:** a standalone file for colleagues, and a Claude Code agent backed by a Python script.
- **Safe by default:** the original input is never modified; the result is written as a new file.
- **Engines kept in step:** `parity_test.py` checks that the Python and PowerShell classification engines give identical output.

## Layout

```
*.html, *.bat        standalone tools
.claude/scripts/     Python and PowerShell engines, build and parity scripts
.claude/agents/      Claude Code agent definitions
```

`Fix Activity Order.bat` is a drag-and-drop wrapper around the Python script and needs Python installed.
