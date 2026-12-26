<!-- ha-marketplace:exclude-start -->
[![hacs_badge][hacsbadge]][hacs] [![hainstall][hainstallbadge]][hainstall]
<!-- ha-marketplace:exclude-end -->
# ha_sonnenbatterie
Homeassistant integration to show many stats of Sonnenbatterie
that should work with current versions of Sonnenbatterie.

<!-- ha-marketplace:exclude-start -->
[![Validate with hassfest](https://github.com/weltmeyer/ha_sonnenbatterie/actions/workflows/hassfest.yaml/badge.svg)](https://github.com/weltmeyer/ha_sonnenbatterie/actions/workflows/hassfest.yaml)
[![Validate with HACS](https://github.com/weltmeyer/ha_sonnenbatterie/actions/workflows/validate.yaml/badge.svg)](https://github.com/weltmeyer/ha_sonnenbatterie/actions/workflows/validate.yaml)
<!-- ha-marketplace:exclude-end -->

### Tested working with
* eco 8.03 9010 ND
* eco 8.0 DE 9010 ND
* sonnenBatterie hybrid 8.1
* sonnenBatterie 10 performance

### Won't work with older Batteries
* ex. model 9.2 eco from 2014 not working

<!-- ha-marketplace:exclude-start -->
## Installation

Requires **Home Assistant 2025.5** or newer. On older versions HACS keeps the
last release that supports them and doesn't offer newer ones.

This is an **integration**, not an app (add-on). It's installed as a custom
repository: with Home Assistant 2026.11 or newer through the built-in
**Marketplace**, on older versions through **HACS**. This button opens the
repository in either of them:

[![Open your Home Assistant instance and open this repository in the Marketplace / HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)][marketplace_repo]

### 1) via the Marketplace (Home Assistant 2026.11 or newer)
1. Go to **Settings** > **Marketplace**.
2. Select **Add from link** in the upper-right corner and enter this repository
   under **GitHub link**: `https://github.com/weltmeyer/ha_sonnenbatterie`.
   Select **Add**; if you're asked for the type, choose **Integration**.
3. Select `sonnenbatterie` in the list and install it. The latest release is
   selected automatically. Only select a different version if you've been told
   to do so by one of the maintainers.
4. Set up the integration (see [Adding or enabling the integration](#adding-or-enabling-the-integration)).
   If Home Assistant asks for a restart first (**Settings** > **System** >
   **Repairs**), restart it.

> [!NOTE]
> Already installed through HACS? Nothing to do: when you update to Home
> Assistant 2026.11, HACS content moves to the Marketplace automatically and
> keeps receiving updates.

### 2) via HACS (Home Assistant 2026.10 or older)
> [!IMPORTANT]
> You <ins>need to have [HACS](https://hacs.xyz) installed</ins>, and you need to add this
> repository as a custom **integration repository** to HACS.
1. [Add a custom **integration** repository](https://www.hacs.xyz/docs/faq/custom_repositories/) to HACS using this as the repository URL:
   `https://github.com/weltmeyer/ha_sonnenbatterie`
2. Once the repository is added, use the search bar and type `sonnenbatterie`
3. Use the 3-dot menu to the right of the list entry (not the one at the top bar!) to download/install the integration.  
   The latest release is automatically selected. Only select a different version if you've been told to do so
   by one of the maintainers.
4. After you press download and the process has completed, you have to __Restart Home Assistant__ to install the
   dependencies required by the integration
5. Setup the `sonnenbatterie` custom integration

### 3) Manual installation

1. Using your tool of choice open the directory (folder) where your HA configuration resides, e.g. where the
   `configuration.yaml` is
2. If you don't have a `custom_components` directory (folder) there, create it
3. In the `custom_components` directory (folder) create a new folder called `sonnenbatterie`
4. Download _all_ the files from the `custom_components/sonnenbatterie/` directory (folder) from this repository
5. Place the files you downloaded in the new directory (folder) `sonnenbatterie` you created
6. Restart Home Assistant
7. Setup the sonnenbatterie custom integration as described below (see [Adding or enabling the integration](#adding-or-enabling-the-integration))

<!-- ha-marketplace:exclude-end -->

## Adding or enabling the integration

<!-- ha-marketplace:exclude-start -->
> [!IMPORTANT]
> The integration must be [installed](#installation) before you can start to add or enable it!
<!-- ha-marketplace:exclude-end -->

### 1) My Home Assistant

Just click the following Button to start the configuration automatically:

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)][hainstall]

### 2) Manual

- Open the Home Assistant we interface
- Go to `Configuration -> Integrations` and click the "Add Integration" button in the lower right corner
- Search for "sonnenbatterie", select the correct entry and click on it
- This starts the configuration of a new Sonnenbatterie instance. Make sure to
  - provide the correct IP address of your Sonnenbatterie within your network
  - set the update interval to a reasonable value (default 30 s, minimum 1 s)

## Sensors
The main focus of the integration is to provide a comprehensive set of sensors
for your SonnenBatterie. Right after installation the most relevant sensors 
are already activated.

> [!TIP]
> If you want to dive deeper, just head over to your Sonnenbatterie device
> settings, click on "Entities" and enable the ones you're interested in.

## Documentation
- [Sensors](https://github.com/weltmeyer/ha_sonnenbatterie/blob/master/docs/sensors.md): all sensors and controls, with
  details on discharging blocked, battery care and the status LED (with a
  dashboard card)
- [Energy dashboard](https://github.com/weltmeyer/ha_sonnenbatterie/blob/master/docs/energy-dashboard.md): which sensor goes
  into which field, and how the energy sensors count
- [Cascades](https://github.com/weltmeyer/ha_sonnenbatterie/blob/master/docs/cascades.md): master and slaves
- [Actions](https://github.com/weltmeyer/ha_sonnenbatterie/blob/master/docs/actions.md): operating mode, charging and
  discharging, battery reserve, time-of-use schedules


## Problems and/or unused/unavailable sensors
Depending on the software on and the operating mode of your Sonnenbatterie some
sonsors may not be available. The integration does its best to collect as many
values as possible.

If you feel that your Sonnenbatterie doesn't provide a sensor you think it
should, or something doesn't work as expected, please download the
diagnostics from

_Settings -> Devices & Services -> Integrations -> Sonnenbatterie -> (⋮) -> Download diagnostics_

and attach the file to
[a new issue](https://github.com/weltmeyer/ha_sonnenbatterie/issues), along
with what you'd like to see or what went wrong. The file contains the full
data returned by your Sonnenbatterie, the integration's state and its
entities. Serial numbers and IP addresses are replaced by placeholders
(`serial_1`, `ip_1`, …), passwords and tokens are removed. In a cascade,
please download it for the master and for each slave.


## Screenshots :)
![image](https://user-images.githubusercontent.com/1668465/78452159-ed2d7d80-7689-11ea-9e30-3a66ecc2372a.png)

<!-- ha-marketplace:exclude-start -->
## Development
The tests run a real Home Assistant core against simulated batteries
(`tests/fake_battery.py`), built from real sb_info reports with all serial
numbers and other identifiers replaced (`tests/fixtures`). They also run on
GitHub for every push and pull request.

```shell
python3 -m pip install -r requirements.txt -r requirements_test.txt
python3 -m pytest
```

The dev container (`.devcontainer`, for VS Code and Zed) installs both.

GitHub runs them on two Home Assistant versions: the one in `requirements.txt`
and the minimum in `hacs.json` (`requirements_test_min.txt`, Python 3.13).

<!-- ha-marketplace:exclude-end -->

---
[hacs]: https://hacs.xyz
[marketplace_repo]: https://my.home-assistant.io/redirect/hacs_repository/?owner=weltmeyer&repository=ha_sonnenbatterie&category=integration
[hacsbadge]: https://img.shields.io/badge/HACS-Custom-orange.svg?style=for-the-badge&logo=homeassistantcommunitystore&logoColor=ccc

[hainstall]: https://my.home-assistant.io/redirect/config_flow_start/?domain=sonnenbatterie
[hainstallbadge]: https://img.shields.io/badge/dynamic/json?style=for-the-badge&logo=home-assistant&logoColor=ccc&label=usage&suffix=%20installs&cacheSeconds=15600&url=https://analytics.home-assistant.io/custom_integrations.json&query=$.sonnenbatterie.total
