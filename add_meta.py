#!/usr/bin/env python3
"""Scan a directory for video files, find or download posters, and embed them using ffmpeg.

Usage: python add_meta.py [directory]

Requirements: `ffmpeg` on PATH and Python package `requests`.
"""
from pathlib import Path
import subprocess
import shutil
import sys
import requests
import tempfile
import os
import argparse

VIDEO_EXTS = {'.mp4', '.mkv', '.mov', '.m4v', '.avi'}
POSTER_EXTS = ['.jpg', '.jpeg', '.png']


def find_local_poster(video_path: Path):
    for ext in POSTER_EXTS:
        candidate = video_path.with_suffix(ext)
        if candidate.exists():
            return candidate
    return None


def wikipedia_poster_url(title: str):
    session = requests.Session()
    # Try opensearch to get the canonical page title
    params = {
        'action': 'opensearch',
        'search': title,
        'limit': 1,
        'namespace': 0,
        'format': 'json'
    }
    r = session.get('https://en.wikipedia.org/w/api.php', params=params, timeout=10)
    r.raise_for_status()
    data = r.json()
    if len(data) >= 2 and data[1]:
        page_title = data[1][0]
    else:
        # fallback: use the original title
        page_title = title

    # Query pageimages for original image URL
    params = {
        'action': 'query',
        'titles': page_title,
        'prop': 'pageimages',
        'piprop': 'original',
        'format': 'json'
    }
    r = session.get('https://en.wikipedia.org/w/api.php', params=params, timeout=10)
    r.raise_for_status()
    q = r.json()
    pages = q.get('query', {}).get('pages', {})
    for pid, page in pages.items():
        orig = page.get('original')
        if orig and orig.get('source'):
            return orig['source']
    return None


def download_image(url: str, dest: Path):
    r = requests.get(url, stream=True, timeout=20)
    r.raise_for_status()
    with open(dest, 'wb') as f:
        for chunk in r.iter_content(8192):
            if chunk:
                f.write(chunk)
    return dest


def embed_poster_ffmpeg(video: Path, poster: Path):
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        print('ffmpeg not found in PATH; skipping embedding for', video)
        return False

    ext = video.suffix.lower()
    # Create a temp output file in same dir to avoid cross-device issues
    outfd, outpath = tempfile.mkstemp(suffix=ext, dir=str(video.parent))
    os.close(outfd)
    out = Path(outpath)

    try:
        if ext in {'.mp4', '.m4v', '.mov', '.avi'}:
            cmd = [
                ffmpeg, '-hide_banner', '-loglevel', 'error',
                '-i', str(video), '-i', str(poster),
                '-map', '0', '-map', '1',
                '-c', 'copy',
                '-disposition:v:1', 'attached_pic',
                '-y', str(out)
            ]
        elif ext == '.mkv':
            # For MKV use -attach
            cmd = [
                ffmpeg, '-hide_banner', '-loglevel', 'error',
                '-i', str(video),
                '-attach', str(poster),
                '-metadata:s:t', 'mimetype=image/jpeg',
                '-c', 'copy',
                '-y', str(out)
            ]
        else:
            # Generic attempt
            cmd = [
                ffmpeg, '-hide_banner', '-loglevel', 'error',
                '-i', str(video), '-i', str(poster),
                '-map', '0', '-map', '1',
                '-c', 'copy',
                '-disposition:v:1', 'attached_pic',
                '-y', str(out)
            ]

        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if res.returncode != 0:
            print('ffmpeg failed for', video, res.stderr.decode(errors='ignore'))
            out.unlink(missing_ok=True)
            return False

        # Replace original atomically
        backup = video.with_suffix(video.suffix + '.bak')
        try:
            video.replace(backup)
            out.replace(video)
            backup.unlink(missing_ok=True)
        except Exception:
            # Attempt non-atomic fallback
            if backup.exists():
                backup.replace(video)
            print('Failed to replace original file for', video)
            return False

        print('Embedded poster into', video)
        return True
    finally:
        if out.exists():
            out.unlink(missing_ok=True)


def process_directory(directory: Path, dry_run: bool = False):
    for p in sorted(directory.iterdir()):
        if not p.is_file():
            continue
        if p.suffix.lower() not in VIDEO_EXTS:
            continue

        print('\nProcessing', p.name)
        poster = find_local_poster(p)
        if poster:
            print('Found local poster:', poster.name)
            if dry_run:
                print('Dry-run: would embed poster into', p.name)
            else:
                embed_poster_ffmpeg(p, poster)
            continue

        # No local poster; try Wikipedia
        title = p.stem.replace('.', ' ').replace('_', ' ')
        print('Searching Wikipedia for', title)
        try:
            url = wikipedia_poster_url(title)
        except Exception as e:
            print('Wikipedia lookup failed:', e)
            url = None

        if not url:
            print('No poster found for', p.name)
            continue

        print('Downloading poster from', url)
        try:
            poster_path = p.with_suffix('.jpg')
            download_image(url, poster_path)
        except Exception as e:
            print('Failed to download poster:', e)
            continue

        if dry_run:
            print('Dry-run: would embed downloaded poster into', p.name)
        else:
            embed_poster_ffmpeg(p, poster_path)


def main():
    parser = argparse.ArgumentParser(description='Apply posters to video files')
    parser.add_argument('directory', nargs='?', default='.', help='Directory to scan')
    parser.add_argument('--dry-run', action='store_true', help='Do not call ffmpeg; only show actions')
    args = parser.parse_args()

    dirp = Path(args.directory).resolve()

    if not dirp.exists() or not dirp.is_dir():
        print('Directory not found:', dirp)
        sys.exit(1)

    process_directory(dirp, dry_run=args.dry_run)


if __name__ == '__main__':
    main()
