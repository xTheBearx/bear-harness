# <img src="src/bear_harness/icons/bear-harness-64.png" alt="" width="44"> Bear Harness

Bear Harness is an FPGA code editor that connects your project to AI chat websites and APIs.
Ask questions about selected code, compare a proposed change with the original, and
approve or decline it before it reaches your files. You can also let the assistant
run commands, compile or simulate VHDL and Verilog, and use MCP servers.

- **Agents** lists the AIs at work for you, how each one stands and which of them needs you.
- **Code** shows project files and proposed edits side by side with the assistant.
  It highlights VHDL, Verilog, SystemVerilog, Tcl, ModelSim `.do`, constraints such as XDC,
  SDC, QSF and UCF, Python, C, C++, JSON, XML, YAML, INI, Makefiles and memory files.
- **Browser** lets you choose a website and check which message box, send button and
  reply Bear Harness found.
- **Git** lets you review changes, commit, manage branches, sync with a remote and resolve
  conflicts. You can use it without a chat account.
- **Assistant** shows your requests, the responses and any actions waiting for approval.

## Before you use a site

- **Check its terms.** Some sites forbid automated use, and breaking the terms can get your
  access suspended. Duck.ai's terms (checked 25 December 2026) prohibit "automated querying",
  so there the harness fills in the message box and **you press Ask**. Whether that is enough to
  satisfy the terms is for you to judge. For a work site, check your employer's policy.
- **What the AI reads goes to the website,** or to the provider of an API or outside agent. It can read the
  project folder without asking. Files that often hold secrets (`.env`, keys, credentials) need your
  approval first.
  An agent can tell another agent what it read, so that can reach the other one's website or
  provider as well.
- Qwen's website terms (checked 25 December 2026) forbid "using bots to access the Service" and
  output by "automated or programmatic means". Its models can be run on your own computer instead,
  as described below.
- Bear Harness does not get around CAPTCHAs, rate limits or bot checks. It stops and hands
  over to you.

## Install and start

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and
[Git](https://git-scm.com/downloads), then run these commands in a terminal on
Windows, macOS or Linux.

```sh
git clone https://github.com/xTheBearx/bear-harness.git
cd bear-harness
uv run --locked --no-dev bear-harness
```

On the first launch, uv sets up Python 3.12 and installs the app's dependencies.
This can take a few minutes. To start Bear Harness again, open a terminal in the
`bear-harness` folder and repeat the last command. To open a project directly,
add its folder path after `bear-harness`.

1. Choose **File → Open project…** and select your project folder.
2. Switch to **Browser**, choose a website and sign in if needed.
3. Press **Ctrl+Shift+L** to write a request. **Enter** sends it and **Shift+Enter** starts a new line.

Press **Ctrl+K** to find any command of the menus by its name and run it.

In **Settings → Appearance**, choose **System**, **Light** or **Dark**. Changes take effect
when you press **Apply** or **OK**. Use the search box to find website and tool settings.

Bear Harness stores settings and browser profiles in `.bear-harness` in your home
folder. Set `BEAR_HARNESS_HOME` before starting the app to use another location.

For installation with pip, see [Installing without uv](DEVELOPMENT.md#installing-without-uv).

## Working with Git

Open a project and press **Ctrl+5**. Bear Harness uses the Git installed on your computer.
If the folder belongs to a repository, the view covers that whole repository. Check the
root path at the bottom before staging everything. In a folder outside a repository, choose
**Initialize…** to start one or **Clone…** to copy a repository into an empty folder.

### Review and commit

1. Save your edits in **Code**, then choose **Changes** in Git. Select a file to see its
   patch. A file with both staged and unstaged edits appears in both groups.
2. Select one or more files and choose **Stage**. Review the **Staged** group. **Unstage**
   keeps your edits on disk. **Discard changes…** replaces unstaged edits with the staged
   version and cannot be undone.
3. Enter a commit message and choose **Commit** or press **Ctrl+Enter**. **Amend last
   commit** replaces the previous commit. Avoid amending commits others have pulled.
4. Use **Fetch…** to check the remote, **Pull…** to merge or rebase its changes and
   **Push…** to publish. Check the destination and choose **Set upstream** for a new branch.
   **Push all tags** publishes tags separately.

Configure your name, email and any remote sign-in in Git first. Bear Harness runs Git
without a terminal prompt. Use a credential helper or SSH agent for private remotes.
Keep passwords and tokens out of URLs. Open trusted repositories only, as Git can run
local hooks and configured helpers.

Use **Show** to switch sections, or open the **Git** menu for the full command list.
Right-click a row for commands that apply to it. Press **Ctrl+F** to filter the current
list, **Esc** to clear the filter and **F5** to refresh after changes outside the app.

| Section | What you can do |
| --- | --- |
| Changes | Review patches, stage or unstage files, commit and resolve conflicts. |
| History | Browse earlier and newer commits across branches, inspect a patch, copy a hash, cherry-pick or revert. |
| Branches | Create, switch, rename, delete, merge or rebase. A remote branch can start a local tracking branch. |
| Tags | Create lightweight or annotated tags and delete local tags. |
| Stashes | Save unfinished work, optionally include untracked files, preview, apply, pop or drop a stash. |
| Remotes | Add a remote, inspect fetch and push addresses, change the address or remove the remote. |

### Resolve a conflict

1. Select a file under **Conflicts**. Compare **Current**, **Base** and **Incoming**.
   During a rebase, **Current** is the new base and **Incoming** is the commit being replayed.
2. Move between conflicts with **F7** and **Shift+F7**. Choose **Use current**, **Use
   incoming** or **Use both**, or edit **Result** directly. **Ctrl+Z** undoes an edit.
3. Review the complete result, then choose **Stage result**. If another program changed the
   file, Bear Harness asks you to review the new version before replacing it.
4. Repeat for the remaining files. Review **Staged** and choose **Continue** for a merge,
   rebase, cherry-pick or revert. **Abort…** can discard resolution work. **Skip…** drops
   the current commit where Git permits it. For a stash conflict, commit when ready.

**Whole file** lets you keep one side or stage a deletion. Binary files, symbolic links,
non-UTF-8 files and sides over 2 MiB use whole-file choices. For text with mixed line endings,
the result editor uses the first line ending in the working file. Resolve submodule conflicts
with Git directly. Patch previews stop at 1 MiB. Choose **Output…** to inspect a command's
messages if something goes wrong.

### Use Git with an assistant

Open the repository root. Under **Settings → MCP servers**, choose **Add Git server**
and **Apply**, then start a new chat. **Read only** offers nine tools for inspecting
the repository. **Read and write** enables all 39 tools, including conflict resolution
and push. Bear Harness asks before each Git write. Check the arguments and remember
that a diff can send private code to your chat website.

For other MCP clients, use the installed `bear-harness-mcp` command. See the
[Git MCP guide](docs/GIT_MCP.md) for setup, permissions and the full list of tools.

## Sending files and code along

The AI can read project files itself, but each file it asks for takes another message. To save
that, send them with your request:

- **Type `@`** and choose a file, as in `Add a reset to @rtl/counter.vhd`. A file whose name you
  simply write, such as `counter.vhd`, goes along too if it fits in the message and only one file
  has that name.
- **Select code** and press Ctrl+L, or right-click and choose **Ask the assistant about this**.
  With no selection, the assistant receives the whole file if it fits.
- **Right-click a file** in the list and choose "Send along with the request".

What will be sent is shown above the box, with an × to leave it out. If a file is too long for one
message, the first part is sent and the AI is told to read the rest. Files that may hold secrets
are never sent without asking you.

## Undoing what the AI changed

When the AI is done, a **Files changed** card lists the files, each with an **Undo** button. You can
also press **Redo** afterwards. If a file has changed again since, you are asked first. The AI is told
about it with your next request. In the editor, Ctrl+Z also goes back past the AI's changes.

Undo covers files the AI edits or creates. It does not cover what commands or MCP servers change.
The cards are gone once the program is closed, so use Git or another version control for anything
important.

## Approvals

The AI may read, list, search and compile project files freely. Every edit, command, simulation
and MCP call waits for **Allow** or **Decline**. To steer it instead, type what it should do and
press Send. In place of you, [a lead](#agents-that-lead-others) can decide some of this.
"Allow all edits this session" and "Allow this tool this session" count for the chat that asked.
They last until you change project or close the program. Commands and Git writes always ask.

[Outside agents](#set-up-an-outside-agent) have tools of their own, so read there what can be
stopped.

File tools cannot leave the project folder, or the copy of the agent, or change `.git`. Commands and MCP servers you
approve can do anything you can, so read them first.

## Agents

An agent is an AI with a chat of its own. Every open chat is one. Open **Agents** to see them all:
the figures at the top count them by state, and pressing one shows only those. Choose an agent to
see its conversation in the Assistant panel and to write to it. **Enter** goes to the request box.

### Set up a website agent

Press **New website agent…** or Ctrl+Shift+N. Choose a website or add another, give the agent a name
and a task, and choose [who presses send](#who-presses-send). Then sign in on the page, if the
website asks for it. As soon as the message box is there, the window says that the agent is ready.
Nothing is typed or sent for that. Press **Finish** to close the window. It never closes by itself,
and the page keeps working in the background.

If the message box is not found, press **Pick the message box** and click it on the page. You then
see which parts were found, and Bear Harness writes "Reply with the word ready." and reads the
answer. To do this for any website, tick **Check the page and send a test message** in the first
step, or press **Check and test…** when the agent is ready. You can skip the test.

The send button and the reply often show up only during a chat, so Bear Harness looks for them with
your first request. If it cannot find one, it says so in the conversation. Press **Pick the send
button** or **Pick the reply text** there and click it on the page. Your request then goes out, or
the reply is read, by itself.

**Cancel** closes the page again. A website you added stays.

**Show page** brings the page of an agent back in a window, over any view. When you press send
yourself and are in Agents, that window opens when a message is ready, and closes once you sent it.

The agent is told its name and task with your first request. Agents with a name are in the list
again the next time you start Bear Harness, see [After a restart](#after-a-restart).

### Change the settings of an agent

Right-click an agent in Agents, in **Arrange…** or on its tab in Browser and choose **Settings…**.
By keyboard, use the menu key or Shift+F10, or **Agent settings…** in the Agents menu. It works for
any agent, also for one that is not open. **About**, in the Assistant panel, shows the same for the
agent in front.

- **Name, role and task** count with the next request. The website or model keeps its chat.
- **Website:** another one starts a new chat there.
- **Who presses send** counts for all agents on that website.
- **Model, address and key** of an API agent: another one starts a new chat.
- **Program and model** of an outside agent: it keeps its conversation, unless you choose another
  kind of program.
- **Reports to** sets its lead. **Arrange…** also sets what it may decide if it leads others.
- **Work in its own copy of the project** counts with the next request, see
  [its own copy](#give-an-agent-its-own-copy-of-the-project).
- **Remove agent…** forgets its name and task, and deletes what was saved of its conversations and
  messages.

A website agent cannot become an API or outside agent, or the other way round. Add a new one for
that.

### Give an agent a role and a lead

Both setup windows ask for them, and you can change both later in the settings of the agent.

**Role** says what kind of work it does: coder, reviewer, tester, researcher, writer, or one you
describe yourself. The agent is told its role with its first request, and the agents that work with
it know it too. A role describes work and allows nothing. Edits and commands still wait for whoever
may approve them.

**Reports to** puts the new agent under one that is there already. The line below says what that one
may approve for it. Leave it at **You** to keep the agent to yourself.

### After a restart

An [outside agent](#set-up-an-outside-agent) goes on with its own conversation after a restart, if
its program still has it. No other agent keeps its chat when you close Bear Harness or that chat: a website opens a new one, and
what an API was sent is not saved. An agent that had worked before is grey in the list then, and
its state reads "Forgot its last chat". You can use it like any other.

Its first request, from you or from another agent, also tells it who it is, what it is for, who its
lead is and how to work here. It is told that it worked here before and knows nothing of that. What
was said then is not sent again, so tell it what it needs. Nothing you allowed then counts any
more. After that the agent looks like the others. You still find the old texts under **Show what was
said earlier**.

### Set up an API agent

An API agent needs no website. It works with a key from a provider, or with a model on your own
computer, and it can work beside website agents. Press **New API agent…** or Ctrl+Shift+A:

1. **Provider:** **Anthropic**, **OpenAI format** for any address that speaks it, or **This
   computer** for Ollama and llama.cpp.
2. **Key:** paste one, or name an environment variable that holds it. A model on this computer
   needs none.
3. **Check**, beside the model, asks the provider for its models. That costs nothing and shows
   whether the key works. Changing a field or closing the window stops it.
4. Choose the **model**, give the agent a name and a task, and press **Add agent**.

It reads, edits and runs commands with the same tools and approvals as a website agent. The whole
conversation goes to the provider with every request, so start a **New chat** for new work. If a
request fails or you stop it, **Go on** asks again from where it was. **Change model or key…** on
the About page starts the chat again with other settings.

#### Where keys are kept

A key you paste is saved in the key store of your system: Windows Credential Manager, the macOS
Keychain, or Secret Service and KWallet on Linux. It is saved for one address and is sent nowhere
else. Bear Harness never writes it to a file or to the debug log.

If your computer has no such key store, the window says so. A key you paste is then forgotten when
you close Bear Harness. To keep one, put it in an environment variable and choose **From a
variable**. Key stores that only write a plain file are not used.

#### What API agents cost

Agents shows what each one spent today, and its About page shows the total. Prices for Anthropic's
models come from its price list of December 2026. For other providers, enter the price that the
window asks for. Without a price the cost reads "not measured". Models on this computer are free.

There is no limit on what they spend until you set one. **At most a day**, on the About page of an
API agent and in its setup window, counts for all API agents together, and 0 takes it away again.
At the limit nothing more is sent until tomorrow. A request that is already on its way can go a
little over it, and agents whose price is not known are not counted. The figures are an estimate,
so the bill of the provider is what counts. Most providers let you set a limit there too.

### Set up an outside agent

An outside agent is another AI program on your computer that works along with your agents: Claude
Code, Codex, or any program that speaks the [Agent Client Protocol](https://agentclientprotocol.com)
(ACP). Press **New outside agent…** in Agents:

1. **Program:** Claude Code, Codex or another agent, for which you enter the command that starts it in
   this mode. Its own guide names that command.
2. **Check**, beside the command, looks whether it is installed and signed in. Nothing is sent for that. If something is
   missing, the window shows the command to run in a terminal.
3. Give the agent a name, a role and a task, choose who it reports to, and press **Add agent**.

It uses the sign-in that the program already has. Bear Harness never asks for it, reads it or saves
it. From then on it is an agent like the others: it writes to them, takes over work, answers in
rooms, leads others or has a lead, and has the HDL tools and your MCP servers.

It works in [its own copy of the project](#give-an-agent-its-own-copy-of-the-project) unless you
untick that, so you see all its changes before they reach your files. That matters here, because it
edits files and runs commands with tools of its own.

#### What can be stopped

| Program | What comes to you or its lead first | What does not |
| --- | --- | --- |
| Claude Code | Every edit, command and web page, and files outside its folder or with secrets, also where its own settings allow them | Reading and searching in its folder |
| Codex | Every edit, and every command that has to leave its sandbox | Commands in its sandbox, which can read everything on your computer that you can, but change nothing. Rules in its own settings can let more through |
| Another agent | What that program asks for | What it does not ask for |

What an agent did without asking is marked "without asking" in the conversation, as far as its
program tells. An edit that was allowed can be undone like any other.

For this, Claude Code leaves out its hooks, its MCP servers and the settings in the project folder
when it is started here. Your own settings count. It is told to read `CLAUDE.md` by itself. Codex is
started in its mode `read-only`.

**Stop** ends what the agent is doing, with every command it started. When you close Bear Harness,
nothing of it keeps running.

#### Plans, keys and cost

- **Claude Code:** your own, unchanged Claude Code is started in the mode it has for scripts. It can
  be signed in with a Claude plan, a Console account or an API key. Anthropic lets you sign in to
  Claude Code with your plan, and says that `claude -p` counts for the limits of that plan. It does
  not let other programs offer a Claude sign-in of their own, and Bear Harness has none. This is
  from [its terms](https://code.claude.com/docs/en/legal-and-compliance) as read on 1 January 2027.
  They may change, so check them. An API key is the route Anthropic names for programs.
- **Codex** needs Codex and `codex-acp`, a small program that lets others talk to it. It uses a
  ChatGPT plan or an API key, as you signed in. OpenAI recommends an API key for automated work.
- **Cost** shows only if the program tells it. Claude Code tells an estimate for API keys, which
  counts for the [limit a day](#what-api-agents-cost). With a plan, Agents shows "on its plan". Codex
  does not tell a cost, so Agents shows "not measured" and no limit here can count it.

### Who presses send

At first **you** press send on every website. You can let Bear Harness do it, for each website by
itself: **About** in the Assistant panel, **Send by** above the page in Browser, a right-click on
the agent, **Settings**, and the setup window all show and change the same setting. It counts for
all chats with that website, from the next message.

Some websites' terms restrict automated use. Check them before you switch this on.

### Agents that write to each other

Any agent can write to any other, whether it works on a website or through an API. Ask for it in
your own words, such as "Let tester check this and fix what it finds". Each agent is told who else
is there, with the task you gave them, so a good task helps the others to ask the right one. It is also
told to write only to ask, to hand work over, or to say that it is blocked or finished.

A long conversation loses its beginning: some websites leave it out, and programs such as Claude Code go
on with a summary. So after every ten requests the next one tells the agent again who it is, its lead,
what it may decide, the others and the note of its room. The request after a summary does too, if the
program tells of it, as Claude Code does.

A message goes out when the turn of the agent that wrote it is over. So if an agent creates a file
and asks another one to review it, the file is saved by then, whatever it did first. If an edit is
declined or a command fails, the messages that were to go out after it are taken back, and the agent
is told to look at that first. If the turn is stopped or breaks off, they are held back for you.

An agent does not wait for an answer. It ends its turn, and the answer starts its next one. An agent
at work gets its messages when its turn is over, and one that is not open gets them once you open
it. Where you press send yourself, you do so for these messages too.

What another agent writes never counts as your word. It is marked with its sender, it cannot pass
for a tool call, and every edit and command that follows from it still waits for an approval. If
it names a file with @, that file is not sent along.

**Messages**, at the top of Agents, lists them all with what became of each. Choose one to read all
of it, to withdraw it while it waits, or to send it again if it failed.

| Delivery | Meaning |
| --- | --- |
| Waiting | The sender is not done yet, the other agent is at work or not open, or the sender wrote too much in a minute. |
| On its way | It is being put on the page, or sent to the provider. |
| On the page, not sent | You press send on this website. |
| Sent, no answer yet | The other agent works on it. |
| Answered or Read | It is done. |
| Held back | It goes out when you say so. |
| Failed | The reason is beside it. The sender is told, unless you stopped it. |
| Not known if it arrived | Bear Harness was closed in the middle. It is never sent again by itself. |

**Stop** ends the turn of the agent in front and holds back what waits for it, until you write to it
or let the messages go. After a restart, all messages that waited are held back too.

**Rules…**, also in the Agents menu, sets the limits for all agents. 0 switches one off.

| Limit | At first | What happens |
| --- | --- | --- |
| Messages in a row between two agents without you | 12 | Both are paused, and you are asked. |
| Messages from one agent in a minute | 6 | More than this wait in line. |
| Minutes without an answer | 10 | The sender is told, and can ask another agent. |
| Dollars a day for all API agents | none | See [what API agents cost](#what-api-agents-cost). |

Writing to an agent, or letting its messages go on, starts its count in a row again. As there is no
limit on money until you set one, the first limit is what stops two paid agents from answering each
other for ever.

### Give an agent its own copy of the project

Agents usually work in the project folder itself, as you do. When several of them edit at once, one
can trip over the half-finished work of another. Give such an agent a copy of its own: tick **Work in
its own copy of the project** in its settings or when you set it up. The copy is made with its next
request and looks just like the project at that moment, with your changes that are not committed yet.

Edits and commands of that agent then change its copy only. You still approve them, or its lead does.
**Nothing of it gets into the project until you bring it in**, whoever approved the edits.

Press **Copies…** at the top of Agents, or **Bring in…** below an answer, to see what an agent
changed. Choose a file to see what it would change in your project, untick what you do not want, and
press **Bring in**. **Undo** takes those files out again, until the agent gets its next request.

- **Ready:** nothing in the project is in its way.
- **Merged:** the project changed too, in other lines. Both changes are kept.
- **Decide:** you or another agent changed the same lines. Choose a side for each place, or edit
  the result, and press **Keep this result**. **Whole file** takes one of the two files as it is.
- **By hand:** a link, or a repository inside the project. Bear Harness does not bring it in.

What changes in the project comes into the copy by itself when the agent gets its next request. Where
both changed the same lines, its copy stays as it is until you decide.

**Git ignores some files**, such as installed packages and results, so a copy does not have them.
Press **Ignored files…** to choose what the copies need all the same. Repositories inside the project
are empty folders in a copy.

**Throw away…** deletes a copy. It first names the files that did not go into the project. Bear
Harness never deletes a copy by itself: when you switch copies off for an agent or remove it, its
copy stays in the list, and after a restart you are told if there is work left in it.

Other agents can look into a copy, for example to review it, and are told how. They cannot change it.
When you [hand work over](#hand-work-over), the next agent can go on in the same copy.

A copy is a repository of its own, so Git in there changes nothing in your project. It has the commits
and branches that the project had when the copy was made. Later ones come in as changed files only.
Commits made there stay there: what you bring in are the files. A project without Git
can have copies too, but Git has to be installed. Copies are in `.bear-copies` in your home folder,
and hold all files of the project that Git does not ignore.

**A copy is no cage.** A command can still reach any file that you can, and MCP servers work on the
project itself. Such a command always comes to you if it names a place outside the copy, but what a
script does when it runs cannot be seen before.

### Hand work over

Right-click an agent and choose **Hand over its work…**, or use the Agents menu. The window shows
what the next agent gets: what the work is for, the last 12 messages and the files that were changed.
Change the text as you like, choose who goes on, and press **Hand it over**. While the agent is at
work, wait or press **Stop it** first.

An agent can hand its work over too, such as when another one suits it better. The next one gets the
same, and its answer goes to whoever asked in the first place. It gets no rights with that: what was
said before is marked as quoted and approves nothing.

### Ask several agents the same

Press **Ask several…**, at the top of Agents. Tick who to ask and write your question. They all get
the same words and only answer: in that turn Bear Harness refuses their edits and commands. An MCP
tool still asks you first. The answers come in side by side. **Go on with this answer** tells that
agent to carry it out, and lets the others know without starting them. You can close the window in
between. Earlier questions are in the list at its top.

An agent can write to several others at once as well. It gets their answers together, once all are
there. One that is late, or whose message is held back, is not waited for.

An agent that is not open is opened when you ask it, hand work to it or write to it in a room.

### Rooms and tasks

Every lead has a room with the agents under it, under **Rooms** at the top of Agents. It opens by
itself when you give an agent a lead, and goes when the lead has none left. It shows what they write
to each other. Below, write to one of them or to all.

At the top of a room is its task list. You and the lead add tasks, and the agents take them. A task
belongs to one agent at a time, and each agent has one task at a time. **Start work** asks as many
agents as there are free tasks to take one and to go on until none is free. Adding a task alone tells
nobody. When a task is done, the list shows what came of it, and the lead reads it with its next
message.

If no task is free when an agent ends the turn in which it finished one, its lead is told at once, so
it can plan more. That starts a turn of the lead, which can cost money. It is not told while the agent
still has a message to work on or waits for an answer.

The lead can name the files and folders that a task is about, and so can the agent that takes it. If
another agent is at work on a task with the same files, in any room, the agent that takes it is warned
and its lead gets a note. Both tasks show ⚠ in the list. It is a warning only and locks no file.

**Room settings…** has two things for the room you look at:

- **Pinned note** holds up to 1000 characters for everyone in the room, such as how to name a branch.
  The agents are told it with their next request, one that joins later too. Only you can change it.
- **Tell the lead when an agent is free and no task is left** is on at first.

A task is free again when its agent is stopped, fails, is closed, gets another lead or ends its turn
without finishing it, unless it waits for an answer. It is also free after a restart. If the agent
hands its work over, the task goes along. You can set a task free, mark it as done or remove it.

An agent can also tell its room something, such as the name of a port. The others read that with
their next message. It starts no work and needs no answer.

### Send a request at set times

Open **Schedules** at the top of Agents and press **New schedule…**, or right-click an agent and choose
it there. Choose the agent, write the request and say when it goes out: once, at a time on the days you
tick, or at intervals of five minutes or more. The list shows when each one is due and what came of the
last time. **Send now** sends it once more, and **Pause** keeps it for later.

- It goes out only while Bear Harness is open with the project it was made in. A time that was missed is
  marked and not made up for, unless you tick **If Bear Harness was closed then, send it late**. Then it
  goes out once, however many times were missed.
- An agent at work gets the request when it is done. One that is closed is opened in the background. If
  the request before is not done yet, for example because an edit still waits for you, that time is
  skipped.
- On a website where you press send, the request waits on the page until you do.
- A schedule has no right of its own. Each edit and command needs the same approval as always, by you or
  by the lead of the agent. It does not count as you being there: an agent that you stopped stays
  stopped, and two agents that are paused stay paused.
- An API agent can spend money while you are away. The limit for each day under **Rules…** counts, and
  there is none until you set one. Outside agents have no such limit in Bear Harness.
- After three requests in a row that failed, the schedule is paused and says why.

Schedules are saved in `schedules.json` in the folder of Bear Harness, also if you save no conversations.

### Agents that lead others

In the list of agents, drag an agent onto the one that should lead it. To take it out again, drop it
below the list. The line at the bottom says what a drop does, and a red frame marks a place that
cannot be, such as an agent under the one you drag. Without a mouse, open the menu of an agent with
the menu key or Shift+F10 and choose **Reports to**. A lead can have a lead itself.

If the agent is at work, Bear Harness asks before it moves it, whichever way you use. It then goes on
with what it is doing, and its answer still goes to whoever asked for it. A request that waits for
its old lead goes to the new one, or to you if that one may not decide it. One that waits for you
stays with you.

The agents are told: the new lead that it got an agent and what that one is for, the old lead that
it has it no more, and the agent itself who leads it now. Such a note shows in the conversation at
once. It goes along with what that agent gets next, so it starts no work, costs no request of its own
and does not count as a message in a row. If you move an agent back before anyone read a note, the
notes are taken back.

**Arrange…**, at the top of Agents and in the Agents menu, shows the same as a tree and sets what
each lead may do.
At first every agent reports to you. Changes count at once, also for what waits now.

Each agent is told who its lead is and that it should carry out the tasks the lead gives it, report
back, and say so when it cannot. What you tell an agent yourself comes first. A message from its lead
is marked as a task. It approves no edit or command, and a text that only claims to be from the lead
counts for nothing. Whether an AI follows such a task well depends on the AI.

A lead gets the requests of the agents under it and allows or declines each with a reason. You set
what it may do:

| For the agents under it, it may | At first |
| --- | --- |
| Approve their edits | On |
| Approve their commands and simulations | On, but off for a website agent |
| Stop them, to give them something else to do | On |
| Start new agents under itself, 4 at most | Off |

A request goes to the nearest lead above that may decide it, and to you if there is none. A lead
never decides its own requests. Some things come to you even under a lead: Git writes, files that may
hold secrets, and MCP tools, the network and files outside the project. Each has a tick under
**Rules…**. Three have none and are always yours: a change of who leads or what a lead may do, a
command that Bear Harness cannot read with certainty, and going on after 25 steps.

While a lead decides, you can press **Decide it myself**. Its decision and its reason then stand in
the conversation of the agent that asked, and under **Decisions**, at the top of Agents, with exactly
what was asked. You can still undo an edit. What a command did cannot be undone. **Take authority
back** ends a lead's right to approve anything, with one press.

If a lead is stopped, not open, fails, ends its turn without deciding or takes longer than the
minutes under **Rules…**, the request goes to the stand-in you chose for it, or to you. So does a
request too long for the lead to see whole, and an edit to a file in which you have unsaved changes.

Only a call of one tool with the code of that one request counts as a decision, and only the lead
that was given the code can use it. Saying "I approve" does nothing, and neither does text in a file,
a page or a message that claims you allowed something. A lead can still be talked into a bad
decision about something it may decide, as any AI can. So keep these points in mind:

- Bear Harness judges a command by its words, not by what the program it starts will do. `make` or
  a test can run anything. A lead that may approve edits and commands can have an agent under it
  write a script and run it.
- The requests, with the lines an edit changes, are sent to the website or provider of the lead.

### What is saved

Conversations and messages are saved for 30 days in `messages.db`, in the `.bear-harness` folder of your
home folder. On Linux and macOS, other users of the computer cannot open that file. It is not encrypted.
It holds what you and the agents wrote, the tasks of each room, one line for each thing an agent did, and
each request that was decided, with the lines an edit changes. The note and the settings of a room are in
it too, and stay until you change them or remove its lead. It does not hold the contents of files that an
agent only read, and never the keys of API agents or the sign-in of outside agents. What an outside agent
saves itself is up to its program. A password you type into a chat is saved as you typed it.

When an agent starts a new chat, **Show what was said earlier** brings back its last conversation
in this project, for you to read. The agent itself does not know it any more.

To save nothing, untick **Save conversations and messages for 30 days** under **Rules…**. That also
deletes all that was saved so far. Messages that still wait are then lost when you close Bear Harness.

## Chats and tabs

The view bar switches between **Agents**, **Code**, **Browser**, **Debug log** and **Git**. Code
and Browser each show their own tabs. Use **+** to open another tab. Drag tabs into a different order,
and close one by middle-clicking it or clicking **×**.

| Action | Shortcut |
| --- | --- |
| Switch to Agents, Code, Browser, Debug log or Git | Ctrl+1 to Ctrl+5 |
| Set up a website agent | Ctrl+Shift+N |
| Go back or forward in your view history | Alt+Left or Alt+Right |
| Open a project or a file | Ctrl+Shift+O or Ctrl+O |
| Close the current tab or reopen a closed file | Ctrl+W or Ctrl+Shift+T |
| Show or hide Project files or Assistant | Ctrl+B or Ctrl+Shift+B |
| Zoom the editor or reset to 100% | Ctrl+mouse wheel or Ctrl+0 |
| Open settings | Ctrl+, |
| Show help | F1 |

- **Code tabs** have the name of their file, with a * while it has unsaved changes. A file you open
  gets its own tab, or fills the empty code window you are in. All of them show the same project.
- **Browser tabs** each hold one chat with its own website and its own conversation in the
  Assistant panel. Choosing another website in a tab starts a new chat there. **New chat** opens
  the same website in another tab.

The Assistant shows the browser tab you used last, with its website at the top. Several chats can
work at the same time: go to another browser tab, or press **New chat**, and send a request there.
Each chat keeps its own conversation, approvals and **Stop**. A sign on the browser tab tells how
it stands.

| Sign | Meaning |
| --- | --- |
| ◐ | The AI is at work. |
| ⚠ | It needs you: to approve something, press send or sign in. |
| ✓ or ✕ | It ended, or stopped with a problem, while you were in another chat. |

When a chat you are not looking at needs you, the status bar says so. Click that to go there. The
view never changes by itself for another chat. While any chat is at work, you cannot close its tab,
change the project or open Settings. Chats with one website share the pause between automatic
messages. A website in a separate Edge window has one browser tab here, so it runs one chat at a
time; New chat then opens a new tab in that Edge window.

Chats can work on the same files. An AI cannot replace a whole file that changed since it last read
it, whether you or another chat changed it. It is told to read the file again. An edit of a few
lines goes ahead if those lines are still as it expects, and keeps the other changes.

Changing the project starts every chat afresh, as the old ones are about other files.

## Adding a website

Press **Add website...** and give its address (`https://`, or `http://localhost` for a chat page
on your own computer). Sign in on the browser tab if needed. The strip above the page shows
which parts were found:

1. The message box is usually found at once. That is enough to send a first request.
2. Many sites show their send button only after something is typed; it is found then.
3. The reply text is found when the AI answers the first message. A tool call in the answer
   also shows where replies are, even if an earlier guess was wrong.
4. If a part is missing or wrong, press **Pick** and click it on the page. For the reply text you
   click the latest reply, then your own latest message, so the two can be told apart.

If the saved place for replies turns out to hold your own messages, it is found again by itself.
A reply counts as finished once its text stops changing and the page shows no sign that the AI is
still writing, such as a stop button or "Generating response".

If the AI only says what it will do ("I'll check the file first") and stops there, it is asked once
to go ahead. On sites where you press send yourself, that message waits in the box for you.

**Cut-off answers:** when a site stops a long answer and shows a button such as "Continue
generating", the harness presses it if it also presses send there, and asks you to press it
otherwise. It also asks you when the button only says "Continue", as that can mean other things.

**Side panels:** some sites put code in a panel next to the chat (canvas, artifacts). A tool call in
there is run like any other. If the panel holds only code, the AI is asked once to send it as a tool
call. If it keeps using the panel, turn that feature off on the website.

You can also use what the page offers for another answer, such as Duck.ai's **2nd Opinion**. If the
new answer uses a tool, the harness carries on from it. To stay with that AI, press **Continue With
This Answer** on the page before you press Ask; otherwise the result goes to the first AI.

By default you press the site's send button yourself, see [Who presses send](#who-presses-send).
If replies are cut off because the AI pauses to think, raise "Reply is
done after", or set the "Still-writing selector" to something the page shows only while writing.

When the harness sees no Stop button during a reply, it waits up to two extra seconds
after the text stops changing. A Stop button that stays on without progress times out
after `reply_timeout` seconds (180 by default). The harness ignores hidden alternative
answers. If a site changes line breaks or indentation in the message box, the harness
stops before automatic submission. Check the text or use **Copy and paste**.

## Using a model on your own computer

This needs no account, and nothing leaves your computer. [llama.cpp](https://github.com/ggml-org/llama.cpp)
runs a model and gives it a chat page:

```
llama-server -hf bartowski/Qwen2.5-Coder-7B-Instruct-GGUF:Q4_K_M -c 16384
```

Then add `http://localhost:8080` as a website, and let Bear Harness press send there.
Or set up an [API agent](#set-up-an-api-agent) for **This computer** with the same address, which
needs no page. For Ollama the address is `http://localhost:11434`. Give the model room for at
least 16,000 tokens, as `-c 16384` does above, or it forgets its instructions.

The chat page was tested with Qwen2.5-Coder 1.5B and 3B. Models that small handle simple files but
sometimes get file names wrong, so use the largest one your computer runs well.

## Signing in

Bear Harness never sees or stores passwords, PINs or codes. **Open in**, on the browser tab,
sets where a website is used:

| Open in | What it is | Use it for |
| --- | --- | --- |
| This window | The built-in browser, with its own profile for each website | Websites with a password, or none |
| Separate Edge window | Edge (or Chrome) with its own profile for each website | **Smart cards and work accounts** |
| My everyday Edge | The browser you already use, through an extension | When the separate window is blocked |
| Copy and paste | You carry the messages; any browser | When everything else is blocked |

### Smart cards

When you add a website, tick **I sign in with a smart card or my Windows work account**. It then
opens in the separate Edge window. Insert the card, choose the certificate, and enter your PIN
when Windows asks. Take as long as you need.

If the card was not in, or you pressed Cancel, the browser remembers that and does not ask again.
Press **Reopen** (or **Retry card** in the built-in browser) to be asked again.

### What works where

| Method | This window | Separate Edge window | My everyday Edge |
| --- | --- | --- | --- |
| Smart card, client certificate | Yes | Yes | Yes |
| Password and code | Yes | Yes | Yes |
| USB security key | Asks for PIN and touch | Yes | Yes |
| Windows Hello | Uncertain | Yes | Yes |
| Windows account (Kerberos/NTLM) | Set "Windows sign-in hosts" in Settings, then restart | Same | As usual |
| Work account (Microsoft Entra) that needs a company PC | No | Yes, once that Edge profile is signed in | Yes |

Smart card sign-in was tested on Linux: with a software card in the two Edge ways (using Chromium),
and with certificate files in this window. On Windows, none of these has been
tried on a real site yet.

### If your company blocks it

Many companies turn off remote debugging, which the separate window needs. Bear Harness says so if
that is the case. Then there are two other ways:

- **My everyday Edge** needs Microsoft's [Playwright Extension](https://chromewebstore.google.com/detail/playwright-extension/mmlmfjhmonkocbjadbfplnigmagldckm).
  Press Allow in Edge each time it connects. The extension warns that this opens your whole browser
  to the program, with everything you are signed in to. Bear Harness uses only the website's tab.
- **Copy and paste** needs nothing installed. Paste each message into the chat, then copy the reply
  with the website's copy button. A reply that uses a tool is picked up as soon as you copy it.

Ask your IT department before using this with a company website, and don't work around a block.

While the separate window is open, other programs on your computer could connect to it.

**Keep your settings folder private.** It holds signed-in browser sessions and local
[recovery copies](#recovering-unsaved-edits).

## Compiling and simulating

The AI can check its own VHDL, Verilog and SystemVerilog with `hcomp`, the program of
[hdl-compile](https://github.com/xTheBearx/hdl-compile). It is not part of this project: choose
yours under **Settings > HDL tools**. HDL Validator brings one along, in its folder
`resources/tools/hdl-compile`. An AI you are already talking to learns of it in a new chat.

- **After each change** to a VHDL or Verilog file, the file and those that use it are compiled, and
  the errors go to the AI with the result of the change. This only reads files, so it does not ask
  you. You can turn it off.
- **At any time:** the AI can have files of the project compiled, also without asking you.
- **Test benches:** the AI names one, and after your Allow it is simulated with the files it needs.
  "Allow this tool this session" covers later runs, except for designs that open files themselves,
  as those could overwrite something.

You need not list files or their order. Files are found by what they declare: of two with the same
entity, the one in the nearest folder is used. A library name other than `work` is given to the files
that are used under it. Folders that FPGA tools make, such as `project.runs`, are left out.

The AI gets a short answer instead of the whole output:

```
FAILED: 3 errors in counter_tb. The first:
  30 ns, tb/counter_tb.vhd:12: q is 2, expected 1
  40 ns, tb/counter_tb.vhd:12: q is 4, expected 2
  50 ns, tb/counter_tb.vhd:12: q is 6, expected 3
What led to the first one:
counter_tb.q = 2 (0010) since 25 ns, set in rtl/counter.vhd:16: q <= count;
  counter_tb.dut.count = 2 (0010) since 25 ns, set in rtl/counter.vhd:12: count <= count + 2;
```

| Answer | Meaning |
| --- | --- |
| PASSED | It ran to its end without errors, and its checks ran. Checks in a branch that was not taken are listed. |
| FAILED | A check failed, the bench printed a failure, or the run broke off. |
| INCOMPLETE | No error, but the bench stopped before some of its checks, for example waiting for a signal. |
| NOT FINISHED | No error until the time limit or the `stop_time`. |
| NO CHECKS | It ran, but it compares nothing, so it proves nothing. |
| NOT RUN | It does not compile, needs a library that is not in the project, or uses something `hcomp` does not support. |

What counts as a check is found by its wording (`assert`, `$error`, a printed "FAIL", calls such as
`check(...)`), so read a bench before you rely on it. PASSED only means that the bench found nothing.

Vendor libraries such as `unisim` are not in your project, so designs that use them can be checked
only in part, and not simulated.

**Version 0.1.5** of hdl-compile gives wrong results for some designs. Of the 449 test benches in
HDL Validator's library, it fails 9 that newer versions pass, among them I2C and SPI flash models. If
an error makes no sense, try a newer version. Newer versions are also an MCP server, which is
started by itself and gives the AI more tools, such as coverage and waveform questions. Those always
ask first, as they can reach files outside the project.

## MCP servers

For the built-in Git server, see [Use Git with an assistant](#use-git-with-an-assistant).
For additional servers, enter JSON under **Settings → MCP servers**. Keep any existing
entries you want to use.

```json
{
  "mcpServers": {
    "files": { "command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "."] },
    "remote": {
      "url": "https://mcp.example.com/mcp",
      "headers": { "Authorization": "Bearer ${MCP_TOKEN}" }
    }
  }
}
```

`${NAME}` is replaced by an environment variable. Messages from local servers are written to
`.bear-harness/logs`. Servers that need a browser (OAuth) sign-in are not supported yet.

## Editing code

The File, Edit, Search and Lines menus above the editor hold every editing command with its key,
and the buttons next to them the most used ones. Right-click the text for the same commands, and
the file list for a new file or folder.

- **Search** finds and replaces in the open file, with **Match case** and **Whole words**. Whole
  words treats `clk_en` as one word, so looking for `clk` skips it. One Ctrl+Z takes back a whole
  **Replace all**.
- **Lines** indents, comments, duplicates, moves and deletes the selected lines, or the line with
  the cursor.
- Tab and Shift+Tab also indent the selection. Escape closes the search bar.

Drag a file from the current project into Code to open it. The editor preserves line endings
and encoding. If another program changes the file, you can review the conflict before saving.

### Recovering unsaved edits

If the app closes unexpectedly, open the same project to review its recovery prompt.
**Restore edits** brings the drafts back as unsaved tabs. **Ask later** keeps them for
the next time you open the project. Neither action changes your project files.

Bear Harness saves a local recovery copy of the original and edited text about once
a second while you work. The latest keystrokes may be missing after a crash. These
copies are stored unencrypted in your settings folder under `recovery` and removed
when you save or deliberately discard the edits. Treat that folder as private.

Recovery skips filenames the app flags as sensitive, files over the editor's size
limit and projects containing the recovery folder. Only one window per project
records drafts. Save your work regularly, especially when the app warns that
recovery is unavailable.

## Help, updates and diagnostics

**F1** opens the help in a tab beside your files. It starts with what people do most and ends with
all keys. **Search help** leaves the topics that hold every word you type, and Ctrl+mouse wheel
changes the size of the text. The same text is in [docs/HELP.md](docs/HELP.md).

- **Help → Check for updates…** asks GitHub for the newest release and compares it with the version
  at the lower right of the window. Nothing looks by itself, and nothing is installed for you.
- **Help → Open diagnostics folder** shows a short log for when the program breaks: the kinds of
  things it did, the kind of failure and where in the program that was. Names of files, addresses,
  contents and passwords are never in it. It stays in `diagnostics` in your settings folder, in at
  most two files of 256 KB. You can delete it at any time.
- A command or button that is grey says why when you point at it.

## When a website does not work

Open **Debug log** with **Ctrl+4** to see which parts of the page the program found,
how the message was entered, when the reply came, which tools ran and what the website
wrote in its console. After a problem, or when you press **Describe page now**, it
also shows how the page is built around the message box and the reply.

**Copy** takes it all, to paste into a bug report. Your messages, the replies, code and file names
are left out unless you tick **Include messages, replies and code**. The names of your websites and
MCP tools are in it, and a website can write anything in its console, so look it through first.
The log is kept in memory only, and is gone when you close the program. Messages between agents
are in it with their number and state, without their text.

## Limits

- Small chat models sometimes get the tool format wrong. The harness reports the mistake so
  the AI can retry. Choose the strongest model the site offers.
- Long output from a command is shortened in the message. The AI can look up or search the rest
  without running the command again, for the last 10 long outputs.
- Replies may pause while the window is minimised, because browsers stop drawing then.
- Some sites show code in an editor that draws only the lines in view (CodeMirror, Monaco, Ace).
  The harness scrolls through it to read all of it. If a part cannot be read for certain, the call
  is not run and the AI is asked to send it in smaller parts. Monaco shows tabs as spaces, so an
  edit to a file with tabs can fail there.

- Outside agents were tried with the real Claude Code 2.1.355 and Codex on Linux, with a stand-in
  for their AI. On Windows, stopping one ends its programs by force.

## Fonts

Bear Harness bundles [Inter](src/bear_harness/fonts/Inter-OFL.txt) for the interface and
[JetBrains Mono NL](src/bear_harness/fonts/JetBrainsMonoNL-OFL.txt) for code. Both use the
SIL Open Font License.

## Licence

Copyright (C) 2026 xTheBearx and contributors

Bear Harness is free software under the [GNU General Public License, version 3](LICENSE). It comes
without any warranty. If you distribute the program, you must also offer its source code under the
same licence.

## Development

See [DEVELOPMENT.md](DEVELOPMENT.md) for the development environment, tests,
dependency updates and package builds.
