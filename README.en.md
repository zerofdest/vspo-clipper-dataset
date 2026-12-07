# vspo-clipper-dataset

[日本語](README.md) | [**English**](README.en.md) | [繁體中文](README.zh-TW.md)

A dataset of VSPO! (ぶいすぽっ！) YouTube clippers, including their license numbers (許諾番号), channel names, and channel URLs.

## Dataset Files

| File | Description |
|---|---|
| `vspo-clipper.tsv` | Main dataset of VSPO! clipping channels. |
| `Shorts.tsv` | Clipping channels that exclusively publish YouTube Shorts. |
| `blacklist.tsv` | Excluded channels, including official channels, channels without license numbers, and other unsuitable channels. |
| `new_channels.tsv` | Newly discovered clipping channels pending review and classification. |

## Data Format

All dataset files use UTF-8 encoded, tab-separated values (TSV).

The main dataset contains the following fields:

- **ぶいすぽっ！許諾番号** — VSPO! clipping license number.
- **Channel** — YouTube channel name.
- **URL** — YouTube channel URL.

`blacklist.tsv` contains an additional `Reason` field indicating why a channel was excluded.

## Disclaimer

This is an unofficial, independently maintained dataset and is not affiliated with VSPO! or its management. Channel information and licensing status may change over time.
