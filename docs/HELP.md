# Help for Bear Harness

## Start here

What people do most:

| To | Do this |
| --- | --- |
| Open a project | **Ctrl+Shift+O** |
| Write a request | **Ctrl+Shift+L**, then **Enter** to send it |
| Send a file with it | Type `@` in the request and choose the file |
| Ask about some code | Select it in Code and press **Ctrl+L** |
| Change views | **Ctrl+1** to **Ctrl+5**: Agents, Code, Browser, Debug log and Git |
| Find in a file or a list | **Ctrl+F** |
| Find a command by its name | **Ctrl+K** |
| Go one step back | **Esc** |
| Open this help | **F1** |

Your first agent:

1. Open the folder of your project with **File → Open project…**.
2. Press **Ctrl+Shift+N** for an agent that works through a chat website, or **Ctrl+Shift+A** for one that works with a key from a provider or a model on this computer. **New outside agent…** in Agents lets Claude Code, Codex or a similar program join.
3. Fill in the window, and sign in on the page if the website asks for it.
4. Write what you want done. At first you press send on a website yourself.
5. The AI reads the project by itself. Each edit and command waits for you: press **Allow** or **Decline**.
6. Look at the **Files changed** card when it is done. **Undo** takes a change back.

What the AI reads goes to its website or provider. Check that the website and your employer allow this use.

## Agents

An agent is an AI with a chat of its own. **Ctrl+1** lists them all, how each one stands and which of them needs you. Choose one to see its conversation beside the list and to write to it.

- **Settings:** right-click an agent and choose **Settings…**, or press Shift+F10 on it.
- **Role** says what kind of work it does. A role allows nothing by itself.
- **Who presses send:** you, until you change it for that website.
- **Hand over its work…** gives its task, its last messages and its changed files to another agent.
- **Ask several…** puts one question to several agents. They only answer and change nothing.
- **Messages** lists what agents wrote to each other. They write without asking you.
- **Rules…** sets how long they may go on without you, and what is saved.

After a restart, an agent that has lost its chat is grey in the list. It is told who it is with its next request.

## Leads

Drag an agent onto another to put it under that one, or choose **Reports to** in its menu. A lead gives its agents work, and can allow or decline their edits and commands in your place.

- **Arrange…** shows who leads whom, and sets what each lead may decide.
- **Take authority back** ends its right to decide, with one press.
- **Rooms** shows the tasks and messages of a lead and its agents. ⚠ marks tasks at work on the same files.
- **Room settings…** pins a note for everyone in a room, and sets whether the lead is told when an agent is free and no task is left.
- **Decisions** lists what was decided, by whom and why.

Changes of who leads, and of what a lead may do, always come to you. So do Git writes, files with secrets, and what reaches outside the project, unless you untick them under **Rules…**.

## Schedules

A schedule sends a request of yours to an agent: once, at a time on the days you choose, or at intervals of five minutes or more. Press **New schedule…** under **Schedules** in Agents, or right-click an agent.

- **Only while it is open:** nothing goes out while Bear Harness or this project is closed, or while the computer sleeps. A time that was missed is marked. With **send it late** ticked, the request goes out once when the project is open again.
- **An agent at work** gets it when it is done. A closed one is opened behind what you look at. If the request before is not done, the time is skipped.
- **On a website where you press send,** the request waits on the page for you.
- **Money:** the limit for each day under **Rules…** counts. There is none until you set one.
- **No rights:** each edit and command needs the same approval as always, and waits if you are away. What you allowed for the session counts here too.

A schedule that fails three times in a row is paused.

## Copies of the project

An agent can work in its own copy of the project. Tick **Work in its own copy of the project** in its settings. What it changes reaches your files only when you bring it in.

1. Press **Copies…** in Agents.
2. Choose a file to see what it would change in your project.
3. Where you both changed the same lines, choose a side or edit the result.
4. Press **Bring in**. **Undo** takes those files out again.

Bear Harness deletes no copy by itself. A copy is no cage: a command can still reach what you can.

## Approvals

Every edit, command, simulation and call of an MCP server waits for **Allow** or **Decline**. To steer the AI instead, type what it should do and press **Send**.

**Allow all edits this session** counts for the chat that asked, until you change the project or close the program. Commands and Git writes always ask.

Read a command before you allow it. It can do anything that you can do on this computer. Undo brings back files that the AI edited, not what a command did.

## Websites

**Ctrl+3** shows the page of each chat. The strip above it says whether the message box, the send button and the reply were found.

- **Something was not found:** press **Pick** beside it and click it on the page.
- **Work accounts and smart cards:** set **Open in** to **Separate Edge window**.
- **Everything else is blocked:** set it to **Copy and paste**, and carry the messages yourself.

If a website still does not work, open the debug log with **Ctrl+4**. **Copy** takes it for a bug report. Your messages, code and file names are left out of it unless you tick the box for them.

## Code

Files open in tabs. A `*` marks unsaved changes. A change that the AI proposes shows beside the original until you decide.

- **Search** finds and replaces in the open file.
- **Lines** indents, comments, duplicates, moves and deletes lines.
- **After a crash**, open the same project: unsaved edits are offered back.

VHDL, Verilog and SystemVerilog can be compiled and simulated with `hcomp`. Choose it under **Settings → HDL tools**.

## Git

**Ctrl+5** shows your changes, history, branches, tags, stashes and remotes. It uses the Git on your computer.

1. Select files under **Changes** and press **Stage**.
2. Write a message and press **Commit**.
3. **Fetch…**, **Pull…** and **Push…** exchange commits with the remote.

In a conflict, choose a side for each place or edit the result, press **Stage result**, and then **Continue**.

## Settings and your data

**Ctrl+,** opens the settings: appearance, the website in front, MCP servers and HDL tools.

- Settings, the sign-ins of the built-in browser and saved messages are in `.bear-harness` in your home folder. Keep that folder private.
- Conversations and messages are kept for 30 days, unless you switch that off under **Rules…**.
- A key for an API agent is in the key store of your system. Bear Harness never writes it to a file.

## When something goes wrong

- **A greyed button or command** says why when you point at it.
- **Ctrl+K** finds any command of the menus by its name, and says why one cannot be used now.
- **Help → Open diagnostics folder** shows a short log of what kind of thing the program did and what kind of problem it had. It holds no file names, addresses, contents or passwords. It stays on your computer, in at most two files of 256 KB.
- **Help → Check for updates…** looks for a newer release. Nothing looks by itself.
- Report a problem at [github.com/xTheBearx/bear-harness](https://github.com/xTheBearx/bear-harness/issues).

## All keys

| Anywhere | Keys |
| --- | --- |
| Agents, Code, Browser, Debug log, Git | Ctrl+1, Ctrl+2, Ctrl+3, Ctrl+4, Ctrl+5 |
| Back, forward | Alt+Left, Alt+Right |
| Open project, open file | Ctrl+Shift+O, Ctrl+O |
| Close tab, reopen closed file | Ctrl+W, Ctrl+Shift+T |
| New website agent, new API agent | Ctrl+Shift+N, Ctrl+Shift+A |
| Write a request | Ctrl+Shift+L |
| Show or hide project files, the assistant | Ctrl+B, Ctrl+Shift+B |
| Search commands | Ctrl+K |
| Settings | Ctrl+, |
| Help | F1 |
| One step back | Esc |
| Quit | Ctrl+Q |

| In Code | Keys |
| --- | --- |
| New file | Ctrl+N |
| Save, save all | Ctrl+S, Ctrl+Shift+S |
| Undo, redo | Ctrl+Z, Ctrl+Y |
| Cut, copy, paste, select all | Ctrl+X, Ctrl+C, Ctrl+V, Ctrl+A |
| Ask the assistant about this | Ctrl+L |
| Find, replace | Ctrl+F, Ctrl+H |
| Find next, find previous | F3, Shift+F3 |
| Go to line | Ctrl+G |
| Wrap long lines | Alt+Z |
| Indent, unindent | Ctrl+], Ctrl+[ |
| Comment or uncomment | Ctrl+/ |
| Duplicate, delete lines | Ctrl+D, Ctrl+Shift+K |
| Move lines up, down | Alt+Up, Alt+Down |
| Larger, smaller, 100 % | Ctrl++, Ctrl+-, Ctrl+0 |

| In Git | Keys |
| --- | --- |
| Filter the list, refresh | Ctrl+F, F5 |
| Commit | Ctrl+Enter |
| Next conflict, previous conflict | F7, Shift+F7 |
| Use current, incoming, both | Ctrl+Alt+1, Ctrl+Alt+2, Ctrl+Alt+3 |
| Stage result | Ctrl+Alt+Enter |

| In a request | Keys |
| --- | --- |
| Send | Enter |
| New line | Shift+Enter |
