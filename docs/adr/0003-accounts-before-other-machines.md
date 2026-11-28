# Accounts before the tool is reached from other machines

The tool was built to answer only to the PC it runs on, so it had no sign-in. People now want to test it from other machines, so it has accounts:

- With no accounts, it still answers only to its own PC, and not through a proxy or tunnel.
- Once any account exists, every request needs a signed-in session, from its own PC too.
- It won't listen beyond its own PC until an account exists.

Accounts are added on the PC that runs the tool, from the command line. Passwords are stored as scrypt hashes. Sessions are kept in memory, so a restart signs everyone out.

We rejected two alternatives:

- **One shared password:** it couldn't be taken back from one person without changing it for everyone.
- **Relying on whatever hosts the tool (a VPN, GitHub Codespaces):** that would leave the tool open whenever it ran somewhere else.

We also didn't build per-person workspaces or roles. Everyone signed in is trusted equally and shares the open Appraisal.

## Consequences

- Fail closed: if the accounts file is damaged, sign-in stays on and nobody gets in until it's fixed.
- Over the office network the connection is plain http, so passwords cross it unencrypted. Reaching the tool from outside HM needs https in front (a tunnel or Codespaces).
- Exported files are still written on the PC that runs the tool, so they can also be downloaded through the tool.
