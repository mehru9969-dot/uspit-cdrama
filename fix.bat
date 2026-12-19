@echo off
cd /d "%~dp0"
if not exist uploads mkdir uploads
if not exist voices mkdir voices
echo Videos ko browser-friendly MP4 (AAC) banaya ja raha hai...
for %%f in (uploads\*.mp4 uploads\*.mkv uploads\*.avi uploads\*.mov uploads\*.webm) do (
    if exist "%%f" (
        echo Processing: %%~nxf
        ffmpeg -y -i "%%f" -c:v copy -c:a aac -b:a 128k -movflags +faststart "uploads\fixed_%%~nf.mp4"
        if exist "uploads\fixed_%%~nf.mp4" (
            del "%%f"
            ren "uploads\fixed_%%~nf.mp4" "%%~nf.mp4"
        )
    )
)
echo Done!
pause
