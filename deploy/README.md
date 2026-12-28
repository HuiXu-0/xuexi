# 校园学习平台 · 服务器 Docker 部署

本目录是独立 Docker 部署栈的编排文件与说明。**不在服务器构建前端**：本地 `npm run build` 后把 `dist/` 传上去，容器只用 `nginx:alpine` 只读挂载。

## 部署拓扑

```
Internet
  └─ https://campus.intellilearnhub.com  (Cloudflare Tunnel，TLS 由 Cloudflare 提供)
       └─ 127.0.0.1:18080  (campus-web · nginx:alpine，仅绑定服务器回环)
            ├─ /        前端 SPA（dist 只读挂载）
            └─ /api/    反向代理 → campus-backend:8000（仅 Docker 内网）
                             └─ campus-mysql:3306（mysql:8.4，数据卷 campus_mysql_data）
```

- 独立 compose 项目名 `campus-platform`、独立 bridge 网络、独立数据卷；
- 宿主端口只占 `127.0.0.1:18080`，不碰宿主 80 / 8000，也不碰已有的 `zhixue-backend`（systemd 原生运行）与系统 nginx；
- 每个服务都设了 `mem_limit` / `cpus` 与 json-file 日志轮转（10m × 3）；
- Cloudflare Tunnel 里只新增一条 `campus.intellilearnhub.com → http://127.0.0.1:18080`，原 `*.intellilearnhub.com → 127.0.0.1:80` 规则保留不变。

## 服务器目录（`/home/huixu/campus-platform`）

```
docker-compose.yml      # 本仓库 deploy/docker-compose.yml
.env                    # 由 deploy/env.example 复制后填写，chmod 600，不入 Git
backend/                # 本仓库 backend/（app、scripts、migrations、Dockerfile）
uploads/                # 上传的封面图（挂到容器 /app/uploads，需 mkdir -p 创建，不入 Git）
frontend/dist/          # 本地构建产物（dist 的 404.html / index.html / static/）
frontend/nginx.conf     # 本仓库 deploy/nginx.conf
```

## 首次部署

1. **本地构建前端**（试点配置；`VITE_API_BASE` 填子域名，构建时校验必须为 https 且非本机）：

   ```bash
   BASE_PATH=/ VITE_API_BASE=https://campus.intellilearnhub.com VITE_RELEASE_TARGET=pilot VITE_SHOW_DEMO_ACCOUNTS=true npm run build
   ```

   预览构建加 `VITE_SHOW_DEMO_ACCOUNTS=true`，登录页与本地开发一致（演示账号快捷填充 + 登录/注册切换），与后端 `ALLOW_SEED_ACCOUNTS=true` 配套；**正式试点前两者都要关闭/移除**。

2. **上传**：把 `backend/`（排除 `.venv`、`__pycache__`、`tests`、`eval`、`.env`）、`dist/`、`deploy/docker-compose.yml`、`deploy/nginx.conf` 放到上面的目录结构；按 `deploy/env.example` 生成 `.env`（随机密码/密钥、`chmod 600`；注意去掉 Windows CRLF）。

3. **启动**：

   ```bash
   cd ~/campus-platform
   docker compose up -d --build
   docker compose ps
   ```

   首次启动 MySQL 空数据卷时会自动导入 `backend/scripts/schema.sql`。

4. **导入种子数据**（仅预览/演示环境；脚本本身拒绝非本地 `APP_ENV`）：

   - 临时用 `docker-compose.seed.yml` 把 MySQL 绑到 `127.0.0.1:13306`，本地 `ssh -N -L 13306:127.0.0.1:13306` 建立隧道；
   - 本地设置 `APP_ENV=development`、`DATABASE_URL=mysql+pymysql://campus:<密码>@127.0.0.1:13306/campus_platform?charset=utf8mb4`，运行 `python scripts/migrate_seed.py`；
   - 完成后删除 override，重新 `docker compose up -d db` 并 `docker compose restart backend`（清掉旧连接池）。

   种子账号：`student@campus.test` / `teacher@campus.test` / `admin@campus.test`，密码 `campus2026`。

5. **子域名入口**（Cloudflare Tunnel）：在 `~/.cloudflared/config.yml` 的 `*.intellilearnhub.com` 通配规则**之前**插入：

   ```yaml
   - hostname: campus.intellilearnhub.com
     service: http://127.0.0.1:18080
   ```

   `cloudflared` 以 `huixu` 运行，可直接 `kill` 让 systemd 自动拉起（无需 sudo）；修改前先备份 `config.yml`。

## 预览阶段的种子账号开关

`APP_ENV=production` 默认关闭自助注册，并拒绝 `u_student/u_teacher/u_admin` 与 `@campus.test` 邮箱。预览部署在 `.env` 里显式设置：

```dotenv
ALLOW_SEED_ACCOUNTS=true
```

这只为演示/预览保留种子账号登录用。**真实试点或正式上线前必须改回 `false`**，并配置受控名单 `CAMPUS_USER_IDS`（线下核验过的内部用户 ID）；`scripts/check_production_ready.py` 会对该开关给出 `ALLOW_SEED_ACCOUNTS` 警告，库里有演示账号也会报 `DEMO_ACCOUNTS` 阻塞。

前端行为：未登录用户访问任何平台页面（含 `/`）都会被路由守卫送到 `/login`，不会直接进入平台界面；登录后按账号真实角色进入对应首页。

## 日常运维

```bash
cd ~/campus-platform
docker compose ps
docker compose logs -f --tail=100 backend
docker compose up -d --build backend      # 只更新后端
docker compose restart web                # 前端替换 dist 后无需重启（只读挂载）
```

- **备份**：`docker exec campus-mysql sh -c 'mysqldump -uroot -p"$MYSQL_ROOT_PASSWORD" --single-transaction campus_platform | gzip' > backups/xxx.sql.gz`（或使用 `backend/scripts/backup_db.py` 指向容器数据库）。
- **恢复**：先导入新库核对，禁止直接用旧库覆盖新写入。
- **回退**：保留上一版 `dist/` 或上一版 backend 镜像/源码目录，按同样方式替换后 `docker compose up -d`。
- **正式试点前**：关闭 `ALLOW_SEED_ACCOUNTS`、清空种子数据/账号、配置 `CAMPUS_USER_IDS`、接监控告警与定时备份，并完成 M18 的迁移/恢复/回退演练。
