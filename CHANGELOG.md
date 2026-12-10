# Release notes

## 0.1.0-rc.1

First standalone release candidate of Frodo Wi-Fi for headless Linux systems. The terminal menu, connection reports, journal viewer and radio recovery policy grew out of a mini PC that repeatedly lost SSH during Wi-Fi roaming.

- Inspect the current association, radio, signal and IPv4 route from the console or over SSH.
- Scan nearby radios and manage saved Wi-Fi networks.
- Keep a working radio selected and allow time for DHCP to recover before switching. Configure a preferred SSID for failover and return.
- Install the versioned release with a shell command. Local interface names and Wi-Fi credentials stay on the host.
