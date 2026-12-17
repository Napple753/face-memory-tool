"""
FastAPI entry point.

Responsibilities (to implement):
- Serve the built Vue/Vuetify frontend from ./static
- Routes:
    POST /api/upload/excel      -> excel_parser.py
    POST /api/upload/photo      -> save group photo / member photo
    POST /api/detect-faces      -> face_detector.py
    POST /api/composite         -> image_compositor.py (missing-member grid + merge)
    POST /api/export            -> html_generator.py (final single HTML)
    POST /api/export/excel      -> excel_photo_replacer.py (original excel, photos swapped in place)
- Print the reachable URL clearly on startup (see APP_PORT env var).
"""

import os

from fastapi import FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import excel_parser
import excel_photo_replacer
import face_detector
import html_generator
import image_compositor
import paths
import progress_store

app = FastAPI()


class CropBox(BaseModel):
    x: float
    y: float
    w: float
    h: float


class CompositeMember(BaseModel):
    id: str
    name: str
    photoDataUrl: str | None = None
    # Manually adjusted crop of photoDataUrl, in that photo's own pixels;
    # None means crop automatically around the detected face.
    cropBox: CropBox | None = None


class CompositeRequest(BaseModel):
    groupPhotoDataUrl: str
    missingMembers: list[CompositeMember]
    rows: int | None = None
    thumbWidth: int | None = None
    thumbHeight: int | None = None


class ExportMember(BaseModel):
    id: str
    name: str
    division: str
    answerText: str
    x: int
    y: int
    w: int
    h: int
    location: str
    useExcelPhoto: bool = False
    photoDataUrl: str | None = None


class ExportRequest(BaseModel):
    title: str
    compositeImageDataUrl: str
    imageWidth: int
    imageHeight: int
    members: list[ExportMember]


class PhotoReplacementIn(BaseModel):
    sheetName: str
    rowIndex: int
    x: float
    y: float
    w: float
    h: float


class ExcelExportMetadata(BaseModel):
    photoColumn: str | None = None
    groupPhotoWidth: int
    groupPhotoHeight: int
    replacements: list[PhotoReplacementIn]


@app.post("/api/upload/excel")
async def upload_excel(file: UploadFile):
    if not file.filename or not file.filename.lower().endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="Please upload a .xlsx file")
    content = await file.read()
    try:
        result = excel_parser.parse_excel(content)
    except Exception:
        raise HTTPException(status_code=400, detail="Could not read this Excel file")
    # Kept on disk so "download Excel with photos" still works after a
    # browser reload or container restart, without re-uploading.
    progress_store.save_original_excel(content)
    return result


@app.post("/api/detect-faces")
async def detect_faces(file: UploadFile):
    content = await file.read()
    try:
        boxes = face_detector.detect_faces(content)
    except FileNotFoundError as e:
        raise HTTPException(status_code=500, detail=str(e))
    except ValueError:
        raise HTTPException(status_code=400, detail="Could not read this image")
    return {"boxes": boxes}


@app.post("/api/composite")
async def composite(req: CompositeRequest):
    thumb_size = None
    if req.thumbWidth and req.thumbHeight:
        thumb_size = (req.thumbWidth, req.thumbHeight)
    try:
        return image_compositor.build_composite(
            group_photo_data_url=req.groupPhotoDataUrl,
            missing_members=[m.model_dump() for m in req.missingMembers],
            rows=req.rows,
            thumb_size=thumb_size,
        )
    except Exception:
        raise HTTPException(status_code=400, detail="Could not build the composite image")


@app.post("/api/export")
async def export_html(req: ExportRequest):
    try:
        page = html_generator.generate_html(
            title=req.title,
            composite_image_data_url=req.compositeImageDataUrl,
            image_width=req.imageWidth,
            image_height=req.imageHeight,
            members=[m.model_dump() for m in req.members],
        )
    except Exception:
        raise HTTPException(status_code=400, detail="Could not generate the export file")
    return Response(content=page, media_type="text/html")


@app.post("/api/export/excel")
async def export_excel(file: UploadFile, group_photo: UploadFile, metadata: str = Form(...)):
    # The group photo travels as its own file part, not inside `metadata`:
    # Starlette caps non-file form fields at 1 MB (max_part_size), so a
    # base64 data URL of a typical group photo there was rejected with
    # "Part exceeded maximum size of 1024KB". File parts have no such cap.
    try:
        meta = ExcelExportMetadata.model_validate_json(metadata)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid export metadata")

    original_bytes = await file.read()
    group_photo_bytes = await group_photo.read()
    replacements = [
        excel_photo_replacer.PhotoReplacement(
            sheet_name=r.sheetName,
            row_index=r.rowIndex,
            box={"x": r.x, "y": r.y, "w": r.w, "h": r.h},
        )
        for r in meta.replacements
    ]
    try:
        content, replaced_count = excel_photo_replacer.replace_photos(
            file_bytes=original_bytes,
            photo_column=meta.photoColumn,
            replacements=replacements,
            group_photo_bytes=group_photo_bytes,
            group_photo_width=meta.groupPhotoWidth,
            group_photo_height=meta.groupPhotoHeight,
        )
    except excel_photo_replacer.NoPhotoColumnError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception:
        raise HTTPException(status_code=400, detail="Could not generate the export Excel file")
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": "attachment; filename=members-export.xlsx",
            "X-Photos-Replaced": f"{replaced_count}/{len(meta.replacements)}",
            "Access-Control-Expose-Headers": "X-Photos-Replaced",
        },
    )


@app.get("/api/progress")
async def get_progress():
    return progress_store.load_progress()


@app.put("/api/progress")
async def put_progress(request: Request):
    data = await request.json()
    progress_store.save_progress(data)
    return {"ok": True}


@app.delete("/api/progress")
async def delete_progress():
    progress_store.delete_progress()
    progress_store.delete_original_excel()
    return {"ok": True}


@app.get("/api/original-excel")
async def get_original_excel():
    content = progress_store.load_original_excel()
    if content is None:
        raise HTTPException(status_code=404, detail="No original Excel file saved")
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=original.xlsx"},
    )


@app.delete("/api/original-excel")
async def delete_original_excel():
    # Called when a progress JSON is imported without a matching Excel, so a
    # leftover file from an earlier session isn't picked up on reload.
    progress_store.delete_original_excel()
    return {"ok": True}


static_dir = paths.resource_dir("backend", "static")
if os.path.isdir(static_dir):
    app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")


def _check_port_free(port: int) -> None:
    """Bind-and-release probe so a taken port fails with our own clear
    message, rather than uvicorn's internal sys.exit() and log line."""
    import socket
    import sys

    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        probe.bind(("0.0.0.0", port))
    except OSError:
        if getattr(sys, "frozen", False):
            hint = (
                "Close any other copy of this program that may already be running, "
                "or set the APP_PORT environment variable to a free port before "
                "launching it again."
            )
        else:
            hint = (
                "Set APP_PORT to a free port and try again, e.g.:\n\n"
                "    APP_PORT=8001 docker compose up --build"
            )
        print(f"\nPort {port} is already in use. {hint}\n", file=sys.stderr)
        sys.exit(1)
    finally:
        probe.close()


def _wait_until_listening(port: int, timeout: float = 10.0) -> None:
    """Poll the loopback port until the server accepts a connection, so the
    webview window isn't opened against a server that isn't up yet."""
    import socket
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(0.2)
            try:
                probe.connect(("127.0.0.1", port))
                return
            except OSError:
                time.sleep(0.1)


if __name__ == "__main__":
    import sys
    import threading

    import uvicorn

    frozen = getattr(sys, "frozen", False)

    def _pause_if_frozen() -> None:
        # A double-clicked .exe's console closes the instant the process
        # exits, so without this an error message would flash and vanish
        # before the user (likely non-technical) can read it.
        if frozen:
            input("Press Enter to close this window...")

    port = int(os.environ.get("APP_PORT", 8000))
    try:
        _check_port_free(port)
    except SystemExit:
        _pause_if_frozen()
        raise

    url = f"http://127.0.0.1:{port}"
    print(f"Open this in your browser: {url}")

    # 127.0.0.1 only (not 0.0.0.0): this entry point is the manual/exe run
    # path (Docker's CMD runs uvicorn directly instead, see Dockerfile, and
    # still needs 0.0.0.0 to be reachable through Docker's port mapping),
    # so the exe never exposes a port beyond the local machine.
    config = uvicorn.Config(app, host="127.0.0.1", port=port, loop="asyncio", http="h11")
    server = uvicorn.Server(config)
    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()
    _wait_until_listening(port)

    try:
        # Native app window (WebView2 on Windows -- the same engine Tauri
        # itself uses there) instead of the system browser, so the tool
        # doesn't present as "a browser tab pointed at a web server".
        import webview

        # pywebview cancels every download by default (WebView2 backend
        # sets args.Cancel on DownloadStarting), which would silently drop
        # the exported HTML/Excel. Enabled, it shows a Save As dialog.
        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.create_window("Face Memory Tool", url, width=1280, height=860)
        webview.start()
    except ImportError:
        # Not installed -- expected in the plain dev/Docker environment,
        # which doesn't need it. Fall back to the system browser.
        import webbrowser

        webbrowser.open(url)
        try:
            server_thread.join()
        except KeyboardInterrupt:
            pass
    except Exception as e:
        # pywebview installed but failed at runtime (e.g. WebView2 runtime
        # missing on this machine) -- still usable via the browser, but
        # surface why so it doesn't look like it silently did nothing.
        print(f"Could not open the app window ({e}); opening in your browser instead.", file=sys.stderr)
        import webbrowser

        webbrowser.open(url)
        try:
            server_thread.join()
        except KeyboardInterrupt:
            pass
        _pause_if_frozen()
    finally:
        server.should_exit = True
        server_thread.join(timeout=5)
