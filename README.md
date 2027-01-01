# 心月狐 · 桌宠（鸣潮 · DeepSeek）

> 白狐之姿，红瞳浅笑——把《鸣潮》里的「心月狐」请到你的 Windows 桌面上。
> 双击她就能说话，接入 DeepSeek；也能用**麦克风**说话、用**扬声器**听见她的回答。

![预览](app/assets/preview.png)

---

## 一、快速开始

> **不想装 Python？** 直接下载打包版（见「六、打包成 exe」）：`XinyuehuPet-Setup.zip` 解压后运行安装程序；或 `XinyuehuPet-portable.zip` 解压即用。

### 1. 安装 Python 与运行时（一次性）

需要 **Python 3.10+（Windows x64）**，建议 3.14。第三方运行时体积较大（约 900MB），
**不随仓库分发**，按下面命令安装到本地即可（与程序默认查找路径一致）：

```powershell
# PySide6（界面）+ 多媒体
python -m pip install --target app\pylib_qt PySide6-Essentials==6.12.1 PySide6-Addons==6.12.1 shiboken6==6.12.1

# 语音依赖（edge-tts、sherpa-onnx、onnxruntime）+ 摄像头/表情识别（opencv-python）
python -m pip install --target app\voice\pylib edge-tts sherpa-onnx onnxruntime opencv-python

# SenseVoice 语音识别模型（约 230MB，可选：装好才能用麦克风）
python app_qt\setup_voice_model.py
```

**面部捕捉模型**（可选，约 35MB；打包版已内置）：放到 `app/voice/models/` 下即可
- `yunet/face_detection_yunet_2023mar.onnx`（OpenCV 官方人脸检测，约 230KB）
- `ferplus/emotion-ferplus-8.onnx`（FER+ 表情识别，约 34MB）

> 不想装在仓库目录？用环境变量指向你自己的位置即可：
> `XINYUE_QT_LIB`（PySide6 目录）、`XINYUE_VOICE_PYLIB`（语音依赖目录）、`XINYUE_STT_MODEL_DIR`（模型目录）。

### 2. 启动

| 方式 | 说明 |
| --- | --- |
| 双击 `启动桌宠.vbs` | **推荐**。无黑窗、静默启动；首次约 5~10 秒（本地听写模型在后台加载）。 |
| 双击 `启动桌宠.bat` | 同上（会在瞬间闪现一个黑窗，属正常）。 |
| `python -X utf8 app_qt\qt_pet.py` | 命令行直接运行。 |
| 双击 `app_qt\launch_qt.pyw` | 无窗口启动（等效 VBS）。 |

启动后她会出现在屏幕**左侧靠上**的位置（默认 x≈40，可随意拖动）。

---

## 二、怎么和她玩

| 操作 | 效果 |
| --- | --- |
| **双击身体** | 打开对话面板：可打字提问，回车发送；也会显示心月狐的回复。 |
| **按住拖动** | 拖动窗口到你喜欢的位置（会记住位置）。 |
| **单击** | 收起对话气泡。 |
| **右键** | 弹出菜单：对话 / 设置 / 语音开关 / 语音会话 / 隐藏到托盘 / 退出。 |
| **悬停右侧工具条** | 出现 🎙麦克风 · 💬对话 · 🔊语音 · 😊面部捕捉 · ⚙设置 · ▫隐藏 一排按钮。 |
| **🎙 麦克风按钮（持续语音会话）** | **点一下进入持续语音状态**：之后自动循环「聆听 → 识别 → 回答 → 语音播报 → 再聆听」，说完一句会自己接着听，不用每次点。直到你**再点一次麦克风**、右键/托盘菜单里关闭「语音会话」，或点「安静模式」才结束。播报期间不会录到自己的声音；静音空转不提示。状态胶囊会显示「心月狐 · 语音会话中」，麦克风按钮高亮，底部出现聆听条。 |
| **托盘图标** | 单击 = 显示/隐藏；双击 = 召唤；右键菜单含置顶、安静模式、**面部捕捉**、**语音会话**、设置、退出。 |
| **😊 面部捕捉** | 打开后摄像头会定期识别你的表情（开心 / 难过 / 生气 / 惊讶 / 害怕 / 嫌弃 / 不屑 / 平静），心月狐会**主动说一句**并用语音念出来（有 API Key 时由 DeepSeek 生成，否则用内置台词）。工具条上的按钮可随时开关。 |
| **全局快捷键 `Alt+Shift+X`** | 打开设置面板。 |

> 透明区域不挡鼠标；气泡、按钮会拦截点击。首次启动时 Windows 可能询问「是否允许某程序使用麦克风」，请选**允许**。

---

## 三、DeepSeek 接入

1. 点 ⚙（或右键 → 设置，或 `Alt+Shift+X`）。
2. 在「DeepSeek API」里粘贴你的 API Key，选择模型（`deepseek-chat` 或 `deepseek-reasoner`）。
3. 点 **保存**。Key 只保存在本机 `app/userdata/config.json`（已被 `.gitignore` 忽略），不会发往除 DeepSeek 之外的地方。

- **没有 Key 时**：`你是谁 / 今天几号 / 你会什么 …` 约 16 类本地知识（人设、问候、心情安抚、帮助等）仍能正常问答并语音回答；其他问题会礼貌提示去填 Key。
- **有 Key 时**：除「你是谁/时间」类固定问题优先本地答外，其余走 DeepSeek Chat Completions API，并带 8 轮上下文。
- 回答会附带情绪标签，驱动她的**表情与动画**（开心、狡黠、害羞、低落、困倦、不悦、清冷、沉思）。
- 余额不足/网络失败时：给出友好提示，情绪切换为低落，不会崩溃。

---

## 四、语音链路

### 回复（TTS）
- `app/voice/tts_server.py`（127.0.0.1:17322）用 **edge-tts**（微软 Neural 中文女声 `zh-CN-XiaoyiNeural` 晓伊）合成，按情绪调整语速/音高；
  可用环境变量 `XINYUE_TTS_VOICE` 换成其他 edge 音色（如 `zh-CN-XiaoxiaoNeural`）。
  主程序用 **QtMultimedia** 播放到系统默认扬声器。
- 若在线合成失败 → 降级到 Windows 自带 SAPI 语音；`设置 → 语音回复 → 关闭语音` 可安静模式。

### 听写（STT）
- `app/voice/stt_server.py`（127.0.0.1:17323）使用 **SenseVoice-Small int8（sherpa-onnx，本地离线）**，支持中/英/日/韩/粤。
- 麦克风采集由 QtMultimedia `QAudioSource` 完成：16k 单声道 → 编码 WAV → 听写 → 自动填入对话框并发送。
- 首次使用约 2 秒加载模型；最长录 15 秒、连续静音 1.4 秒自动结束。

> 语音服务由桌宠自动拉起，无需手动启动。没有装语音依赖时，桌宠仍可正常文字对话，只是不出声、麦克风不可用。

### 面部捕捉（看表情主动说话）
- 开启方式：设置面板 →「面部捕捉（看表情主动说话）」勾选「开启面部捕捉」；或右键/托盘菜单勾选「面部捕捉」；或悬停工具条点 😊 按钮。
- 识别：`FaceCapture` 用 OpenCV YuNet 人脸检测（失败回退 Haar 级联）+ **FER+ ONNX** 表情模型（8 类：neutral / happy / surprised / sad / angry / disgusted / fear / contempt），约 10fps 推理、帧间平滑 + 连续 3 帧一致才触发。摄像头画面**不会上传**，识别完就丢。
- 互动：识别到表情后，心月狐会切换对应情绪动画，并在冷却后**主动说一句话**（有 API Key 走 DeepSeek 生成，无 Key 用内置台词），同时经 TTS 念出来。
- 需要：摄像头（Windows 10/11 自带的就行）、`opencv-python`、`onnxruntime`，以及 `app/voice/models/yunet/face_detection_yunet_2023mar.onnx` 和 `app/voice/models/ferplus/emotion-ferplus-8.onnx` 两个模型（已随打包版内置）。
- 隐私：摄像头只在勾选开启时使用；关闭后立即停止；设置里点「看看我现在什么表情」可临时识别一次。

### 情境感知（看屏幕/状态，主动给建议）
- 开启方式：**设置面板 →「情境感知（看屏幕/状态，主动给建议）」→ 勾选「开启情境感知」**；也可在托盘菜单、右键菜单或悬停工具条点 👁 按钮开关。**默认关闭**，只有你主动开启才工作。
- 采集内容：
  - **屏幕**：实时视频流（每秒抓一次主屏 → 缩到 480 宽做感知哈希/亮度/主色/变化量，**不落盘**；可选把一帧缩略图发给 DeepSeek 看画面）
  - **前台窗口**：当前窗口标题 + 进程名（例如 Steam / 游戏名）
  - **键鼠活跃度**：Windows `GetLastInputInfo` 的空闲时长（不记录按键内容）
  - **表情/动作**：复用面部捕捉（人脸表情 + 画面变化）
  - **声音**：语音会话的实时电平 / 刚说过的内容
- 触发：每 `评估间隔` 秒评估一次（默认 60 秒，可调 20–300 秒）；**画面变化大时立即触发**（可关）。
- 输出：以心月狐口吻给一句 25 字以内的关心/建议（有 API Key 走 DeepSeek，画面会作为图片一起发；无 Key 用本地规则兜底），气泡显示 + TTS 念出来。
- 设置项：`awareEnabled`（总开关）、`awareScreen`（是否实时截屏）、`awareChangeTrigger`（变化触发）、`awareInterval`（评估间隔秒数）。
- 隐私：**默认关闭**；开启后画面/窗口标题/活跃度等信息会发送给 DeepSeek 用于生成建议；关闭后立即停止，截图不保存到磁盘。
- 依赖：`pywin32`（前台窗口）、`Pillow`（可选，已内置）、OpenCV（复用面部捕捉）。打包版已包含。

---

## 五、外观与动画（贴合心月狐）
- 立绘：来自用户提供的 `1.png`（内心是 JPEG，已转存为真正的 PNG `app/assets/xinyuehu-full.png`，不改原图）。
  - 图标/头像：`app/assets/icon.png|icon.ico` 裁自她的红瞳白狐耳脸部。
- 配色：月白 / 朱红 / 墨黑 / 鎏金；月晕、旋转月轮、碎星、狐火、月亮徽标。
- 动画：
  - 待机呼吸浮动；**说话**时随音阶轻跳；**聆听**时身体微胀 + 声波条；**思索**时歪头；
  - 情绪：开心弹跳、狡黠摇摆、害羞泛红心、低落耷拉、困倦打盹（飘 z）、不悦抖动、清冷去饱和、沉思侧倾。
  - 闲置时偶尔自娱自乐：换个情绪或冒一句小台词。
- 滤镜（设置）：原画 / 月华 / 绯月 / 雾蓝 / 鎏金 / 夜色。

---

## 六、打包成 exe（免安装 Python）

> **推荐用打包版**：无需 Python、无需装依赖，双击即可安装/运行。

### 方式 A：安装版（推荐）

在仓库 Releases 下载 `XinyuehuPet-Setup.zip`，解压后运行其中的 `XinyuehuPet-Setup.exe`：

1. 点击「开始安装」
2. 程序安装到 `%LOCALAPPDATA%\Programs\XinyuehuPet`
3. 自动创建桌面快捷方式与开始菜单项，并启动桌宠
4. 之后从桌面「心月狐桌宠」快捷方式启动；安装目录里的 `uninstall.bat` 可卸载（保留设置）

> 安装程序由 PyInstaller 打包（PySide6 + 便携版 zip），**无需联网**。

### 方式 B：便携版（绿色）

下载 `XinyuehuPet-portable.zip`，解压到任意目录，双击 `XinyuehuPet.exe` 即可。

### 从源码自行打包

```powershell
python -m pip install pyinstaller
python -X utf8 build_tool\build.py
```

产物在 `dist\`：便携版目录、`XinyuehuPet-portable.zip`、`XinyuehuPet-Setup\`（安装程序目录）及 `XinyuehuPet-Setup.zip`。
（打包需要本地已有运行时：`app\pylib_qt`、`app\voice\pylib`、`app\voice\models`。）

### 打包版的用户数据位置

| 内容 | 位置 |
| --- | --- |
| 程序（安装版） | `%LOCALAPPDATA%\Programs\XinyuehuPet` |
| 设置 / API Key / 对话记忆 | `%APPDATA%\XinyuehuPet\userdata` |
| 日志 | `%LOCALAPPDATA%\XinyuehuPet\logs` |

---

## 七、文件结构
```
D:\pet（仓库根）
├─ 1.png                     ← 原始头像（未改动）
├─ 启动桌宠.vbs / 启动桌宠.bat  ← 源码运行方式
├─ README.md
├─ .gitignore                ← 忽略 依赖/模型/用户数据/日志/缓存/打包产物
├─ app\
│  ├─ assets\                ← 立绘、图标、预览图
│  ├─ voice\
│  │  ├─ tts_server.py       ← edge-tts 语音合成服务
│  │  ├─ stt_server.py       ← SenseVoice 听写服务
│  │  ├─ pylib\              ← (不提交) 语音依赖
│  │  └─ models\             ← (不提交) 语音模型
│  ├─ pylib_qt\              ← (不提交) PySide6 运行时
│  ├─ userdata\              ← (不提交) 配置/Key/历史
│  └─ logs\                  ← (不提交) 日志
├─ app_qt\
│  ├─ qt_pet.py              ← 桌宠主程序
│  ├─ persona.js             ← 心月狐人设/知识（备用数据源）
│  ├─ launch_qt.pyw          ← 无窗口启动器
│  ├─ setup_voice_model.py   ← 下载 SenseVoice 模型（可选）
│  ├─ make_preview.py        ← 生成 README 预览图
│  └─ 自我测试.py            ← 一键自测（20 项）
├─ build_tool\
│  ├─ build.py               ← 一键打包（PyInstaller + 安装程序）
│  └─ make_installer_exe.py  ← 生成便携 zip 与单文件安装程序
└─ tests\
   └─ test_qt_pet.py         ← 单元测试（13 项）
```

---

## 八、自测

```powershell
# 单元测试（人设解析、DeepSeek 请求格式、配置持久化）13 项
python -X utf8 -m unittest discover -s tests -p "test_*.py"

# 端到端自测（本地问答 / mock DeepSeek / 真实 TTS 播放 / 麦克风录音转写 / 设置保存）20 项
python -X utf8 app_qt\自我测试.py
```

自测报告写入 `app\logs\selftest_report.txt`（该目录不提交）。

---

## 九、常见问题
1. **听不到声音** → 设置里「试听一句」；检查系统音量、输出设备；「语音回复」需为“自动”。
2. **麦克风没反应** → 系统设置 → 隐私和安全性 → 麦克风，允许 Python；确认默认输入设备。
3. **提示 API Key 无效** → 重新粘贴（没有多余空格）；确认模型权限与余额。
4. **想彻底退出** → 右下角托盘图标右键 → 退出（X 关闭只是隐藏）。
5. **修改默认接口** → 设置里可改 baseUrl（兼容任意 OpenAI 格式端点）。
6. **换一台电脑** → 克隆仓库后执行「一、安装 Python 与运行时」里的命令即可。

---

## 声明

- 《鸣潮》及角色「心月狐」版权归库洛游戏（Kuro Games）所有；本项目为非官方同人作品，仅供学习交流，不用于商业用途，立绘版权归原作者所有。
- 语音合成使用 edge-tts（微软语音服务），请遵守其使用条款。
