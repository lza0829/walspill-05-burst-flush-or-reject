# 志溢（walspill）

自研文件态 WAL + LSM 引擎，带半写/截断注入与多目标 harness。观测页仅用于水位与注入结果，不是业务 CRUD 台。

## 起栈

```bash
cd claude-workspace/walspill/source
docker compose up -d --build
```

- 观测页 http://127.0.0.1:8900
- API http://127.0.0.1:13900/api/健康

## 本地跑套件（无 Docker）

```bash
cd claude-workspace/walspill/source
python -m harness.suite
```
