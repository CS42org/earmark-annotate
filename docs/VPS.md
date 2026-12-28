# Putting Earmark Annotate on a server

You do not need this while the app runs on one computer. Use it when people should label at the same time from different places.

**Tested:** the app itself on Ubuntu with PostgreSQL 18, behind HTTPS, with two people at once, and moving the work there and back.
**Not tested yet:** building and starting the containers, because no computer with Docker was at hand. Expect to check the first start.

## What you need
- A server with Ubuntu or Debian, 2 processor cores and 4 GB of memory (2 GB if you leave out Smart select and Transcribe), and enough disk space for your files twice, because backups hold a copy.
- [Docker with the Compose plugin](https://docs.docker.com/engine/install/).
- An address, such as `labels.example.org`, that points to the server. Ports 80 and 443 must be open.

Before health recordings or other personal data go on a server, settle these first: consent, who may see them, and which country the server is in. The disk itself is only encrypted if you or the provider turn that on.

## First start
Download this project to the server, for example with `git clone`. Then, in that folder on the server:

```sh
sudo sh deploy/setup.sh labels.example.org
docker compose -f deploy/compose.yaml up -d --build
```

The first command makes the passwords in `deploy/.env` and shows a **setup code**. Open the address in a browser. To start fresh, make the owner account with that code. To bring your work from this computer, do the next step instead.

## Bringing your work from this computer
Do this before anyone makes an account on the server. Close the app on this computer. Then make a backup, here for a portable app in `D:\Earmark Annotate`:

```powershell
$env:APM_DATA="D:\Earmark Annotate\data"; & "D:\Earmark Annotate\app\python\python.exe" -m apm.backup save "D:\EarmarkBackup"
```

Copy the whole `EarmarkBackup` folder to the server, for example to `/root/move`. Then, on the server, with the name of your own backup file:

```sh
chmod -R a+rX /root/move
docker compose -f deploy/compose.yaml run --rm -v /root/move:/move:ro app python -m apm.backup restore /move/backup-2026-12-27-120000.zip
```

People, passwords, projects, labels and comments come along. A backup only goes into an empty app, so it can never overwrite anything. Saved AI keys do not come along: each person connects again under **AI connections**. Smart tools are downloaded again under **Smart tools**.

## Backups
- One is made every night at 3:00 (server time, usually UTC) in `deploy/backups`. The newest 14 are kept. Files are copied once, so this stays small.
- **Copy that folder to another place regularly.** A backup on the same server does not help if the server is lost.
- Check one: `docker compose -f deploy/compose.yaml exec backup python -m apm.backup check /backups/NAME.zip`
- See whether last night worked: `docker compose -f deploy/compose.yaml logs backup`
- Make one now: `docker compose -f deploy/compose.yaml exec backup python -m apm.backup save /backups`
- `secret.key`, which unlocks saved AI keys, is left out on purpose, so a stolen backup gives away no AI keys. Labels, names and files in a backup are not encrypted, so keep it private.

## Updating
Make a backup, copy the new version of the project folder over the old one (keep `deploy/.env` and `deploy/backups`), then run:

```sh
docker compose -f deploy/compose.yaml up -d --build
```

Moving to a newer PostgreSQL than 18 is different: make a backup, start with an empty database, and restore.

## How it is protected
- Caddy gets the HTTPS certificate and sends everyone to HTTPS. Only Caddy can be reached from outside. The database has no connection to the internet.
- The app runs without administrator rights, and its program files cannot be changed.
- A new server cannot be claimed without the setup code. Names are not shown before sign-in, and repeated wrong passwords have to wait longer each time.
- There is no second sign-in step, such as a code on a phone. Use long passwords.
