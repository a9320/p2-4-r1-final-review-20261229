# CHUNKS_MANIFEST · givegpt.rar · base64 分块（8 块）

**目标文件**：`givegpt.rar`，47530 字节，SHA-256 `0ddb0fd394d52a0165454a562df01fc61fccc66d8d292a0fce6e7d2839a10bcc`。
**拼法**：按 part01 → part08 顺序，把每个 `chunks/partNN.txt` 的全部文本原样（无换行、无空白）依次拼接，
得到 63376 个字符的 base64 串；`base64.b64decode(...)` 后应为 47530 字节且 sha256 一致。
每块长度是 4 的倍数，可单独解码。

| 块 | 字符数 | 文本 sha256 | 解码字节数 | 解码后 sha256 |
|---|---|---|---|---|
| `part01.txt` | 8000 | `521b80b498002152fbefbd61e2fd6a2d8bbd38cea5e97c3448704ad73489e627` | 6000 | `d87762527c210a5f31b7afcd1da922d0599ef63d89812340f95b0a80cbdc6ffb` |
| `part02.txt` | 8000 | `6fcb4ab16d1d046656cd915836bad931a9501761ae849d6e4334b5cbcb41283e` | 6000 | `84e957d83276bdb9f668e7a49339263baded8e93478f1c00d4bb1d10b86cc8d8` |
| `part03.txt` | 8000 | `c092324a7804d400972ff0e8bd0f88951ade9340713152687bff061ad614b247` | 6000 | `92aeb650bb79e63b10638635003e7d9c68a6802451ba8e3e1d8a088b03b20d6d` |
| `part04.txt` | 8000 | `f62ffd642696158985ff5c69ccb585697fd0a4a4987d3412e97adc801aa6fc44` | 6000 | `b7d7883978bda20f3e1ed849bd0f7ee5c0afdd3053353357336864a7730f00e1` |
| `part05.txt` | 8000 | `197a914ab50bd23fc78a5b2c9abf5dd2b9cde777f7ebba90bdb671424a78bfcd` | 6000 | `4399f223c26a642adab75f1a85584d6592a895fd51ae6068856ea2b3a2ffbfff` |
| `part06.txt` | 8000 | `b1d214fe91a2e0a052401d7a8523d1a1f3eceac840e6a5b6f2e9ddfbc3c6dd7b` | 6000 | `a0db68d27b8fd7caf5f7733be89777f50177e61b3573c084af88b3352117e3b9` |
| `part07.txt` | 8000 | `de2834c67018c54064948a615354438807c9248c29962a2d6b4f12c4676756b0` | 6000 | `f91ee98c1dbba4170a3c240667915d5c4c3e6ff4d78702d33bcfa068bfaeabb9` |
| `part08.txt` | 7376 | `670506cbc8e0c5cb16660e8c48035878732a95d363be25915593822a3a8afff3` | 5530 | `219e20b7ca616ccef1b1d1378491a4345a1956d9c90c2011058ba61732afe879` |

## 机器可读清单（JSON；顺序即拼接顺序）

```json
[{"part": "part01.txt", "chars": 8000, "text_sha256": "521b80b498002152fbefbd61e2fd6a2d8bbd38cea5e97c3448704ad73489e627", "decoded_bytes": 6000, "decoded_sha256": "d87762527c210a5f31b7afcd1da922d0599ef63d89812340f95b0a80cbdc6ffb"}, {"part": "part02.txt", "chars": 8000, "text_sha256": "6fcb4ab16d1d046656cd915836bad931a9501761ae849d6e4334b5cbcb41283e", "decoded_bytes": 6000, "decoded_sha256": "84e957d83276bdb9f668e7a49339263baded8e93478f1c00d4bb1d10b86cc8d8"}, {"part": "part03.txt", "chars": 8000, "text_sha256": "c092324a7804d400972ff0e8bd0f88951ade9340713152687bff061ad614b247", "decoded_bytes": 6000, "decoded_sha256": "92aeb650bb79e63b10638635003e7d9c68a6802451ba8e3e1d8a088b03b20d6d"}, {"part": "part04.txt", "chars": 8000, "text_sha256": "f62ffd642696158985ff5c69ccb585697fd0a4a4987d3412e97adc801aa6fc44", "decoded_bytes": 6000, "decoded_sha256": "b7d7883978bda20f3e1ed849bd0f7ee5c0afdd3053353357336864a7730f00e1"}, {"part": "part05.txt", "chars": 8000, "text_sha256": "197a914ab50bd23fc78a5b2c9abf5dd2b9cde777f7ebba90bdb671424a78bfcd", "decoded_bytes": 6000, "decoded_sha256": "4399f223c26a642adab75f1a85584d6592a895fd51ae6068856ea2b3a2ffbfff"}, {"part": "part06.txt", "chars": 8000, "text_sha256": "b1d214fe91a2e0a052401d7a8523d1a1f3eceac840e6a5b6f2e9ddfbc3c6dd7b", "decoded_bytes": 6000, "decoded_sha256": "a0db68d27b8fd7caf5f7733be89777f50177e61b3573c084af88b3352117e3b9"}, {"part": "part07.txt", "chars": 8000, "text_sha256": "de2834c67018c54064948a615354438807c9248c29962a2d6b4f12c4676756b0", "decoded_bytes": 6000, "decoded_sha256": "f91ee98c1dbba4170a3c240667915d5c4c3e6ff4d78702d33bcfa068bfaeabb9"}, {"part": "part08.txt", "chars": 7376, "text_sha256": "670506cbc8e0c5cb16660e8c48035878732a95d363be25915593822a3a8afff3", "decoded_bytes": 5530, "decoded_sha256": "219e20b7ca616ccef1b1d1378491a4345a1956d9c90c2011058ba61732afe879"}]
```

