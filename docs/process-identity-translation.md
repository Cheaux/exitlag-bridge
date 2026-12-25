# Process identity translation

The native backend attributes sockets to real processes and translates only
explicit mappings to a Windows identity understood by ExitLag. It does not trust
an executable-looking string in arbitrary process arguments.

The Linux desktop launcher accepts an empty game list. Choose the game and
apply the route in the official dashboard first. [Automatic socket handling](architecture.md#automatic-socket-handling)
can verify eligible Wine game connections independently of manual translations.
Use [Advanced mappings](linux.md#advanced-mappings) if the client cannot
identify a game.

## Mapping format

Each non-comment line contains `SOURCE<TAB>WINDOWS_PATH` with a literal Tab.

```text
/opt/games/example/game\tC:\Games\Example\game.exe
wineprefix:/home/USER/Games/example-prefix\tC:\Games\Example\game.exe
```

In the example above replace `\t` with an actual Tab. The source is the real
network-owning native executable, or `wineprefix:` followed by the canonical
Wine/Proton prefix. Windows paths must identify the game selected in ExitLag.

The Linux launcher prepares a private snapshot of the manual mappings on
each launch. It omits the old prefix-wide Forever alias so that other apps in
the same prefix keep their own identities. The installed supervisor checks
ownership, permissions and syntax, then copies the snapshot into its protected
runtime directory. The native helper keeps strict identity checks enabled
even when the file is empty. The firewall queue is scoped to the authorized user.

The macOS adapter instead uses exact allowlisted native executable paths and a
separate user-mode Wine socket companion for each supported WoW client. Its
root helper receives a bounded enable/disable lease, not arbitrary commands.

Historical local network traces are omitted. See
[compatibility](compatibility.md) for tested scope and [architecture](architecture.md)
for details. A mapping's presence alone does not prove real relayed gameplay.
