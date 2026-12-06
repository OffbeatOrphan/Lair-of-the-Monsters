# Videos of a known length (#611)

Five black 16x16 videos of 190 s (3 min 10 s, the length of the sample The Sheep Detectives played as), made with ffmpeg
for `test_videolength.py`: no real release. ffprobe gives 190 s for each but `piped.mkv`.

- `film.mkv`: Matroska, its length in its Info.
- `piped.mkv`: Matroska written to a pipe, so it holds no length.
- `front.mp4`, `end.mp4`: MP4 with its `moov` before or after the video.
- `fragmented.mp4`: MP4 in fragments; its `mvhd` does not give the whole length.
