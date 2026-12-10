# Frodo Wi-Fi agent entry point

For “install this”, “will this work here?”, “what would change?”, or an upgrade on a target machine, use the optional [Frodo Wi-Fi setup skill](.agents/skills/frodo-wifi-setup/SKILL.md). Start with its read-only host assessment. An assessment from a development machine describes that machine alone.

**Starting with just the GitHub URL?** Open the [skill on GitHub](https://github.com/ndx-au/frodo-wifi/blob/main/.agents/skills/frodo-wifi-setup/SKILL.md). It includes a no-clone path to the assessment and the versioned installer. Agents without native skill support can follow the Markdown directly.

For a manual installation or product usage, use the [README](README.md). The product works independently of agent software.

For product changes, run the Python suite and the staged installation test from the repository root. Exercise the terminal menu or recovery path affected by your change in a disposable environment. Keep real passwords, device identifiers, host reports and network configuration outside this repository.

```sh
python3 -m unittest discover -s tests -p 'test_*.py' -v
sh tests/test-install.sh
```
