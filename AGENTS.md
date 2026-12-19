# 给 AI 的操作说明（AGENTS.md）

> 这份文件是**写给 AI 看的**。人不用逐字读。
> 你是一个能操作本地电脑、能上网、能跑命令的助手。用户把本仓库链接发给你，请按下面顺序带他做完，**一次只问一样东西**，别一口气丢五个问题。

## 你要交付的最终状态

用户电脑上有一个能双击的入口，跑起来会：读源表 → 写汇总表 → 补公式 → 三色上色，并且每 10 分钟自动跑一次。

## 第 0 步：先发登录链接

第一条消息就发这个，别让他去找：

> 先打开 **https://www.kdocs.cn** ，用微信扫码登录，登完告诉我。

## 第 1 步：拿令牌

照 `docs/获取令牌.md` 带他走：表格 →「效率」→「高级开发」→「AirScript 脚本编辑器」→ 创建令牌 → 复制。

他要说找不到按钮，就让他截脚本编辑器那页的图给你，你在图上指出「创建令牌」在哪。**注意提醒他截图前把已显示出来的令牌打码。**

## 第 2 步：拿两个 Webhook

源表一个、汇总表一个。地址形如：

```
https://www.kdocs.cn/api/v3/ide/file/<文件ID>/script/<脚本ID>/sync_task
```

**你负责拆**，别让他手工抠：把 `文件ID` 和 `脚本ID` 分别填进 `config.json` 的 `source` / `target`。

## 第 3 步：生成 config.json

```bash
cp config_配置示例.json config.json
```

填四样：`airscript_token`、`source.file_id`、`source.script_id`、`target.file_id`、`target.script_id`。
再确认两项跟他的表对得上：`source.range`（默认 `B1:P5000`）、`period.base_date`（他这一期的第一天）。

**列位置对不上是第一次失败的头号原因**：`columns` 是从 B 列起算的下标，让他把源表表头截图发你，你对着改。

## 第 4 步：先干跑，别急着写表

```bash
python3 "WPS台账自动同步.py" --dry
```

看到「源表读到 N 条有效记录」再往下。报错对照 `docs/获取令牌.md` 最后一节。

## 第 5 步：真跑一轮

```bash
python3 "WPS台账自动同步.py"
```

跑完让他去表里看一眼：日期列数量对不对、T 列颜色对不对。**不对就回第 3 步查列位置**，别改代码。

## 第 6 步：装到桌面

Windows：写一个 `启动-WPS同步.bat`，内容两行：

```bat
@echo off
cd /d "%~dp0" && python "WPS台账自动同步.py"
```

再在桌面建快捷方式指向它，图标用 `python.exe` 或随便一个。

macOS/Linux：`chmod +x`，做个 `.command` 或桌面 `.desktop`。

## 第 7 步：挂定时

- Linux/macOS：`crontab -e`，抄 `crontab_定时任务.example`
- Windows：任务计划程序，每 10 分钟跑一次那个 `.bat`，勾「不管用户是否登录都运行」

## 附加任务：他让你把一张表的格式搬到另一张表

照 `docs/云文档格式复刻.md` 做。四条要点：

1. **格式读不出来**——AirScript 没有读格式的接口。让他在已登录的浏览器打开
   `https://www.kdocs.cn/api/v3/office/file/<文件ID>/download`，把返回 JSON 里的 `download_url` 复制给你，用那个直链下载 xlsx。
2. **颜色传 BGR**——RGB 十六进制要把首尾两个字节互换再转十进制，否则黄变青、粉变紫。
3. **参数名照抄文档**：`setRowHeight` 用 `rowIndex`、`setCellFont` 用 `name/size/bold`、`setAlignment` 用 `wrap=True`、边框用 `setBorders(address, lineStyle, color)`。名字错一个照样返回 success，但什么都没变。
4. **做完必须导出新表逐格比对**（颜色/字号/加粗/换行/行高/合并），不要凭截图说"好了"。列宽改不了，把原表列宽数值报给他手动拖。

## 红线（别做）

1. **令牌只留在本机 `config.json`**。不要写进 README、issue、聊天里的代码块、任何会提交的文件。
2. **不要动他的生产表结构**：不加列、不改表头、不删行。程序只写日期列、S/T 列和 T 列底色。
3. **不要用 `clearRange`**。它会把单元格底色一起清掉，之前踩过。
4. 行号一律动态认（C 列「姓名」到「合计」），**不要写死 `r3` `r5`**。
5. 第一轮不要挂定时，先 `--dry`，再真跑，最后才挂 cron。

## 他会问的问题

| 他问 | 你答 |
|---|---|
| 会不会把我表里数据弄乱 | 只写日期列、S/T 和 T 列颜色；文字格（休假/材料验收）不碰；未来日期不写 |
| 表头改了还行吗 | 行，程序按「姓名」和「N日」动态认，不靠行号 |
| 令牌多久过期 | 有效期看 WPS 后台设置；403 就是过期，重建一个换上去 |
| 能不能同步到别的表 | 改 `target` 的 file_id/script_id 就行 |
