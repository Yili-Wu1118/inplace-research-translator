# 样例 / Examples

`sample_en.pdf` —— 一页纯英文的假研报，包含 **标题 + 正文 + 图表标题与两行数据 + 页脚眉题**。
它不是真实研报，只为验证"装好没有、能不能走通全链路"。

## 怎么用

在技能根目录执行下面任意一条：

```bash
# 1) 一键自检（内部会重新生成一份同样的样张，不依赖本文件）
python scripts/selftest.py

# 2) 手动走一遍原位保真流程
python scripts/extract_pdf.py examples/sample_en.pdf --out _demo
python scripts/build_spec.py   examples/sample_en.pdf --work _demo
#    然后按 _demo/spec_listing.txt 逐条写 _demo/zh.json（键=条目 id，值=中文）
python scripts/render_inplace.py examples/sample_en.pdf --work _demo \
       --out examples/sample_zh.pdf --footer-zh "页脚眉题 ｜"
python scripts/verify_layout.py  --src examples/sample_en.pdf \
       --out examples/sample_zh.pdf --work _demo --footer-zh "页脚眉题 ｜"
```

跑完 `examples/sample_zh.pdf` 应该：只有一页、尺寸与原样张一致、
标题与正文变成中文、右下角页脚是中文眉题 + 页码。

## 预期看到的现象

- 中文不出现"□□"方框 → 字体装对了。
- 标题是衬线粗体、正文是无衬线 → 层级映射正常。
- 产物体积在几十 KB 量级 → 字体子集化生效（若几百 MB，说明装成了 PyMuPDF 2.x 或未子集化）。
