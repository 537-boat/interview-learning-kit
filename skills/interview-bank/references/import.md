# 导入、查重与修订细则

## 定位与调用

使用 Python 3.9+ 标准库。以本文件定位 [bank.py](../scripts/bank.py)、[共享模块](../../common/) 和 [题卡模板](../../interview-learning/assets/question.md)。整套迁移时保留三个目录的相对位置。独立传入已有项目根目录，避免依赖终端工作目录。

以下命令假设三个 PowerShell 变量分别是脚本、项目、来源文件的实际绝对路径。按用户选定的范围替换示例参数。

```powershell
python -X utf8 "$bank" "$project" audit
python -X utf8 "$bank" "$project" import "$source" --branch "核心技术/C 语言" --subject "C语言" --prefix C
```

- XMind 需含 `content.json`。分支从根主题以下开始，选中分支的下层依次为模块、题目和答案。先核实层级，避免误将答案当题目。
- JSON 来源为 UTF-8 数组，每项包括 `module`、`question`、`answer` 和可选唯一 `node`。使用 JSON 时省略分支，题干保持单行。其他来源先核对转换结果。
- `--subject` 指定学科目录，`--prefix` 是 1～8 位大写英文字母。核对脚本预览中的路径、编号、同题跳过和冲突清单。
- 程序按规范化题干识别重复，同节点不同题干会产生冲突。相似题及同题答案变化由 AI 对照原资料检查。不可假设自动去重覆盖了全部语义重复。

## 写入与复查

确认后将 `--apply` 和本次预览码追加到同一条导入命令。没有新增时无需提交。核对实际返回的备份、已写入结果与新增题卡。复跑 audit 和原预览，另行检查配图链接和原文对应关系。audit 只验证数据结构及派生文档一致性。

## 已有题卡修订

修订与导入分别处理。先说明题号、修改依据和差异。经用户明确授权后，按[学习命令](../../interview-learning/references/data-management.md)执行 backup，保留原始答案、用户记录与修订依据，只修改批准的知识栏目。随后 sync 并 audit。遇到冲突立即停止，保留原文件和备份。
