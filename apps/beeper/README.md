# Beeper Server

Flux installs one headless Beeper Server on an amd64 node. The init container downloads and verifies
the pinned Beeper Server and CLI releases from Beeper. The HTTP API and WebSocket listen on
`127.0.0.1:23373` inside the pod. A future worker can reach them from a sidecar.

## Sign in after Flux deploys

Open a shell in the pod and run the CLI:

```sh
kubectl -n beeper rollout status deployment/beeper
kubectl -n beeper exec -it deployment/beeper -- sh

/opt/beeper/beeper setup --remote http://127.0.0.1:23373 --email you@example.com
/opt/beeper/beeper verify status
/opt/beeper/beeper accounts list
/opt/beeper/beeper chats list --limit 10
```

Enter the emailed code and approve the new device from an existing Beeper session. The pod can be
Ready before sign-in. Existing Beeper Cloud connections should appear after sync. If LinkedIn is
connected on-device on your iPhone, it needs its own connection on the server. The CLI's
`/opt/beeper/beeper bridges list` and `/opt/beeper/beeper accounts add` show the available bridges
and sign-in flows.

The PVC stores the database, encryption keys and CLI session. Treat its contents and backups
as credentials. Flux pruning is disabled for the claim, so removing the app from the app
Kustomization retains this data.

## Check LinkedIn before adding a drafting worker

Choose a test chat with an empty draft. Watch for a fresh inbound message, then stop the watcher
and write a test draft. Open the same chat on your iPhone and check the composer.

```sh
/opt/beeper/beeper watch --chat CHAT_ID --include-type message.upserted --json
/opt/beeper/beeper chats draft --chat CHAT_ID --text "Beeper draft sync test"
```

See the [official Beeper CLI setup guide](https://github.com/beeper/cli/blob/main/packages/cli/docs/setup.md)
and [Beeper's guide to connection types](https://help.beeper.com/en_US/chat-networks/using-on-device-chat-network-connections-in-beeper).
