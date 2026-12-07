# vspo-clipper-dataset

[日本語](README.md) | [English](README.en.md) | [**繁體中文**](README.zh-TW.md)

VSPO!（ぶいすぽっ！）YouTube 切片頻道的資料集，收錄切片許可編號（許諾番号）、頻道名稱及頻道 URL。

## 資料集檔案

| 檔案 | 說明 |
|---|---|
| `vspo-clipper.tsv` | VSPO! 切片頻道的主要資料集。 |
| `Shorts.tsv` | 僅發布 YouTube Shorts 的切片頻道。 |
| `blacklist.tsv` | 排除的頻道，包括官方頻道、沒有許可編號的頻道，以及其他不符合收錄條件的頻道。 |
| `new_channels.tsv` | 新發現、尚待審核及分類的切片頻道。 |

## 資料格式

所有資料集檔案皆採用 UTF-8 編碼的 Tab 分隔值格式（TSV）。

主要資料集包含以下欄位：

- **ぶいすぽっ！許諾番号** — VSPO! 切片許可編號。
- **Channel** — YouTube 頻道名稱。
- **URL** — YouTube 頻道 URL。

`blacklist.tsv` 另包含 `Reason` 欄位，用於記錄頻道被排除的原因。

## 免責聲明

本資料集為獨立維護的非官方資料集，與 VSPO! 及其營運方無關。頻道資訊及許可狀態可能隨時間變動。
