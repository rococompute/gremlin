# Gremlin gaps for an untrusted model provider

A gremlin is a thread whose agent is `mini-soma-agent`. The provider, or the model it returns, is the attacker. The guest already runs in a Kykeon unikernel: fixed RAM, an allow-listed network, a broker capability instead of a provider key, and a host volume around Agora's files. That is not a profile for an untrusted provider. The pieces below are what is still missing. The personality and the Solo5 tender are a separate boundary and are listed last.

## The reply is a shell script

`guest_shell` in `effects.soma` starts `/bin/sh -c` with the text of the bash fence. `/bin/sh` is Kykeon's `shell.ml`, not a Unix shell. It still parses expansions, pipes, redirections, and command substitution, and it runs its builtins (`find`, `rg`, `apply_patch`, `rm`, and the rest). `image.soma` tells the model to use that shell. One reply can do everything those builtins can do. The 30-second deadline and the 8 KiB returned to the model only limit what the model sees back.

Missing: the fence is not a script. The guest accepts one program from a fixed list and runs it with an argument array. No `-c`, no pipe, no redirection, no command substitution. A name not on the list does not run.

## The shell can see the broker capability

The guest keeps the capability in `/etc/mini-soma.cap` and the worker sends the conversation with curl. The same disk and the same shell can read that file and call curl. The network allow-list stops other destinations. It does not stop a reuse of the capability.

Missing: only the query path can read the capability and only that path can open the broker. A shell action has no curl and no capability file.

## A landing is a shell command

Self-merge defaults to on (`agora/scripts/threads/cli.py`). The guest image includes the thread client, and a shell action can run it. A provider-controlled reply can land into the host repository and merge it.

Missing: a gremlin's `self_merge` is off and cannot be turned on from the guest. `land` is not a shell command. The host records a diff from the workspace and leaves it pending until something other than this model accepts it.

## One guest can fill the host image

Console logs, the rootfs, and the thread's Git objects sit on the shared host volume (8 GiB on this Mac and asahi, 12 GiB on windows, 512 MiB reserve). The reserve only blocks a new launch. A running gremlin can write until the image is full and stall every other guest on that machine.

Missing: a per-gremlin cap on `console.log` and on the Git objects that guest may add. Crossing the cap stops that guest. It does not consume the rest of the volume.

## The provider receives the workspace

Each query sends the conversation, including the output of earlier actions. File contents the model asked to read leave the machine through the broker. That is required for the model to edit the tree, and it is a disclosure to the provider.

Missing: the workspace handed to this profile contains no credentials and no other tenant's data. The broker route is fixed at boot. The guest cannot change the provider, the URL, or the capability.

## Mail is a second script source

With `AGORA_MAIL=1`, an arrival is inserted into the conversation as a user turn, and the next action is still a shell script. The message is untrusted input with the same power as the model.

Missing: mail text is never a shell action. It is data the fixed tool list can read, or mail is off for this profile.

## The native CLI is the host

`effects.soma` runs the native path as `/bin/bash -c` with the user's environment and filesystem. A 30-second timeout does not make that suitable for an untrusted provider.

Implemented: the native CLI and its ChatGPT wrapper refuse tasks when `MINI_SOMA_TRUST=untrusted`. The Kykeon launcher and ARM guest entry also refuse this setting until the restricted HVT implementation is ready.

## What these pieces do not change

A bug in the personality is a bug in the guest's only kernel. The Solo5 tender is the host boundary, and its snapshot still refuses a guest that has a block device and a network, which a gremlin has. Closing the pieces above means a hostile reply stays inside the listed tools, the fixed broker route, and a pending diff. It does not make that kernel or that tender a substitute for a Firecracker guest boundary.
