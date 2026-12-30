# Git tools for MCP clients

Bear Harness can serve one Git project to an assistant over local standard input and output.
The client starts the server. You do not need to open the desktop app or a network port.

## Connect from Bear Harness

1. Open the root of your Git project in [Bear Harness](../README.md#install-and-start).
2. Go to **Settings → MCP servers**. Keep **Read only** selected to inspect changes and history.
3. Choose **Add Git server**, then **Apply**. Start a new chat.
4. Ask the assistant to check the current branch and list changed files. Bear Harness shows
   the call to `mcp:git:git_status` for approval. Choose **Allow** or **Decline**. To see the
   complete tool list, ask the assistant to use `list_mcp_tools`.

The button adds a `git` entry to the JSON using the app's own Python in isolated mode.
Other servers stay in place. If the JSON is invalid, correct it first. An existing custom
entry named `git` must be edited or renamed by hand.

To change access later, switch between **Read only** and **Read and write** on this page
and press **Apply**. To disconnect, remove the `git` entry from the JSON and press **Apply**.
The server restarts in the new project folder whenever you change projects. Opening a
subfolder of a Git working tree is refused to keep sibling folders outside the session.

### Manual configuration

If you prefer to supply your own entry, use the absolute path to the installed executable.

```json
{
  "mcpServers": {
    "git": {
      "command": "/home/me/bear-harness/.venv/bin/bear-harness-mcp",
      "args": []
    }
  }
}
```

On Windows, use a path such as `C:/Users/Me/bear-harness/.venv/Scripts/bear-harness-mcp.exe`.
With no project argument, the server uses the client's working directory.

## Connect from another client

Choose a local stdio server. Set the command to the installed executable and supply the
absolute path of the project as its argument. These two launch forms are equivalent when
the Bear Harness environment is active.

```sh
bear-harness-mcp /path/to/project
python -m bear_harness.git_mcp /path/to/project
```

The server waits for MCP requests. Use the client's tool list to see arguments, defaults and
allowed choices. All paths passed to tools are relative to the project root and use forward
slashes. Results include structured JSON and a text copy.

## Choose access

**Read-only is the default.** Only the nine inspection tools are available. A diff, commit
message or conflict can contain private content. Check calls before letting a chat website
receive the results.

To enable changes, choose **Read and write** in Bear Harness. For manual configuration,
use `"args": ["--allow-write"]` in the example or add `--allow-write` to the launch
command. Use this only with a trusted client and repository. Git can run local
hooks, and the assistant's Undo card cannot undo MCP changes.

Destructive operations, history rewrites, conflict resolutions and remote operations require
`confirm: true` in the tool arguments. This is a flag supplied by the client. Keep human
approval enabled in the client and check the arguments, especially before sharing commits.
Bear Harness asks you to approve every Git write individually. A session approval for a
read-only tool applies only to that tool.

| Task | Available tools |
| --- | --- |
| Inspect changes and history | `git_status`, `git_diff`, `git_log`, `git_show`, `git_conflict` |
| Inspect references | `git_branches`, `git_tags`, `git_stashes`, `git_remotes` |
| Start a project | `git_init`, `git_clone` |
| Prepare a commit | `git_stage`, `git_unstage`, `git_discard`, `git_commit` |
| Manage branches and tags | `git_branch_create`, `git_branch_switch`, `git_branch_rename`, `git_branch_delete`, `git_tag_create`, `git_tag_delete` |
| Save work for later | `git_stash_save`, `git_stash_apply`, `git_stash_pop`, `git_stash_drop` |
| Combine or undo changes | `git_merge`, `git_rebase`, `git_cherry_pick`, `git_revert` |
| Handle conflicts | `git_resolve`, `git_continue`, `git_abort`, `git_skip` |
| Manage remotes | `git_remote_add`, `git_remote_set_url`, `git_remote_remove` |
| Exchange changes | `git_fetch`, `git_pull`, `git_push` |

## Review a conflict

1. Call `git_status` to identify the operation and conflicted paths.
2. Call `git_conflict` for one path. Review `base`, `ours`, `theirs` and `working`. A missing
   side can mean deletion. During rebase, check the contents carefully before choosing a side.
3. Pass the same `path` and latest `version` to `git_resolve`. Choose `ours`, `theirs`,
   `manual` with the full replacement `text`, `mark` to keep the current working file or
   `delete` to remove it. Each choice stages the result. If the file changed, review it again.
4. Check `git_diff` in `staged` mode. Resolve remaining files and check `git_status` before
   using `git_continue` on an active operation. Aborting can discard your resolution work.

## Confirm a remote

Use HTTPS or SSH addresses without embedded passwords, tokens or query parameters.
Configure authentication in Git. The server masks embedded credentials in remote listings.
To fetch or pull, pass a named `remote` and set `destination` to its exact `url` from
`git_remotes`. To push, use `push_url`, which may be different. Each call accepts a single
destination. If it changes, review the new address before trying again.
