# Security policy

Owen can click, type, send messages and run commands on a real computer, so security reports matter a lot.

## Reporting a problem

Please **do not** open a public issue for a security problem.

Report it privately through GitHub: go to the repository's **Security** tab and choose
**Report a vulnerability**. Include what you did, what Owen did, and the smallest way to repeat it.

You will get an answer as soon as possible. Once a fix is released, you will be credited unless you prefer not to be.

## What counts

Examples of problems we want to hear about:

- An action that should need a spoken "yes" (send, delete, pay, shell command, shutdown) runs without one.
- Text on a web page, in an email, a message or a file makes Owen act on it as an instruction.
- A key, password or card number is spoken, sent to a model, written to a log, or shipped in the installer.
- A way for another program or website to control Owen.

## Supported versions

Only the latest release gets security fixes while Owen is in version 0.x.
