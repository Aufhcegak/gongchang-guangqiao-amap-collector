# 公常路 × 光侨路 高德 24/7 云端自动采集器

- 采集范围：仅穿过公常路 × 光侨路 **1 个信号灯**的四方向主干道（`W->E 400m`、`E->W 396m`、`S->N 405m`、`N->S 412m`）及周边 600 m 交通态势。
- 时间戳：统一按北京时间（UTC+8）写入 `data/amap_directional_travel.csv` 与 `data/amap_traffic_status.csv`。
- 密钥安全：`AMAP_KEY` 仅存于 GitHub Repository Secrets。

## 本地随时拉取最新全天数据
```powershell
cd "C:\Users\xiepe\Desktop\交设\公常路-光侨路_V2_统一重构\00_amap_public_data\github_collector"
git pull
```

## 采完后停用云端定时任务
```powershell
gh workflow disable amap_collector.yml
```
