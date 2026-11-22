#! /usr/bin/env python3

import os
import argparse
import json
import pickle
from datetime import datetime
from pathlib import Path
from typing import Iterable
from pprint import pprint

import numpy as np
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient import discovery

CONFDIR = Path('~/.config/meflib/youtube').expanduser()
SCOPES = ["https://www.googleapis.com/auth/youtube.readonly"]
DATE_FMT = "%Y/%m/%d"


def chunked(xs: list[str], n: int) -> Iterable[list[str]]:
    for i in range(0, len(xs), n):
        yield xs[i:i + n]


def conv_sec(time_str: str) -> tuple[int]:
    if 'H' in time_str:
        tmp = time_str.split('H')
        assert len(tmp) == 2, f'something strange (H), {tmp}'
        hour = int(tmp[0])
        time_str2 = tmp[1]
    else:
        hour = 0
        time_str2 = time_str

    if 'M' in time_str2:
        tmp = time_str2.split('M')
        assert len(tmp) == 2, f'something strange (M), {tmp}'
        minute = int(tmp[0])
        time_str3 = tmp[1]
    else:
        minute = 0
        time_str3 = time_str2

    if 'S' in time_str3:
        tmp = time_str3.split('S')
        assert len(tmp) == 2, f'something strange (S), {tmp}'
        sec = int(tmp[0])
    else:
        sec = 0

    return hour, minute, sec


def update(cs_file: str, playid: str,
           data_path: Path) -> bool:
    os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"

    api_service_name = "youtube"
    api_version = "v3"

    flow = InstalledAppFlow.from_client_secrets_file(cs_file, SCOPES)
    # credentials = flow.run_console()
    credentials = flow.run_local_server(port=0)
    youtube = discovery.build(api_service_name, api_version,
                              credentials=credentials)

    next_page_token = None
    video_ids = []
    while True:
        request = youtube.playlistItems().list(part="contentDetails",
                                               maxResults=50,
                                               playlistId=playid,
                                               pageToken=next_page_token,
                                               )
        response = request.execute()

        for item in response.get("items", []):
            content = item.get("contentDetails", {})
            video_id = content.get("videoId")
            if video_id:
                video_ids.append(video_id)

        next_page_token = response.get("nextPageToken")
        if not next_page_token:
            break

    details = {}
    for vids in chunked(video_ids, 50):
        request = youtube.videos().list(part="snippet,contentDetails",
                                        id=','.join(vids), maxResults=50,)
        response = request.execute()

        for item in response.get('items', []):
            video_id = item.get('id')
            if not video_id:
                continue
            snippet = item.get('snippet', {})
            content = item.get('contentDetails', {})
            details[video_id] = {'title': snippet.get('title', ''),
                                 'duration': content.get('duration', ''),
                                 'published': snippet.get('publishedAt', ''),
                                 'desc': snippet.get('description', ''),
                                 }
            if False:
                pprint(item)
                input('>>> Enter to continue')
    with open(data_path, 'wb') as f:
        pickle.dump(details, f)

    print(f'data saved at {data_path}, total length={len(details)}.')
    return True


def main(args):
    CONFDIR.mkdir(exist_ok=True)
    conf_file = CONFDIR/'config.json'
    if not conf_file.is_file():
        print('config file is not found.')
        return

    with open(conf_file, 'rb') as f:
        conf = json.load(f)
    cs_file = conf['client_secrets']
    if args.playlistId is None:
        pid = conf['playlistId']
    else:
        pid = args.playlistId
    data_path = CONFDIR/f'data-{pid}.pkl'
    ret = True
    if args.update:
        ret = update(cs_file, pid, data_path)
    elif not data_path.exists():
        ret = update(cs_file, pid, data_path)
    if not ret:
        print('failed to update data.')
        return

    with open(data_path, 'rb') as f:
        data = pickle.load(f)

    video_ids = []
    pubs = []
    pubs_sec = []
    durs = []
    durs_sec = []
    for vid in data:
        video_ids.append(vid)
        pub = datetime.fromisoformat(data[vid]['published'])
        pubs.append(pub)
        pubs_sec.append(pub.timestamp())
        dur = conv_sec(data[vid]['duration'][2:])
        durs.append(dur)
        durs_sec.append(3600*dur[0]+60*dur[1]+dur[2])
    pubs_sec = np.array(pubs_sec)
    durs_sec = np.array(durs_sec)

    if args.sort == 'none':
        indices = np.arange(len(video_ids))
    elif args.sort == 'duration':
        indices = np.argsort(durs_sec)
    elif args.sort == 'publish':
        indices = np.argsort(pubs)
    if args.reverse:
        indices = indices[::-1]

    fil = np.ones_like(indices, dtype=bool)
    if args.play_time is not None:
        st_pt = args.play_time[0]*60
        end_pt = args.play_time[1]*60
        fil_pt = np.where((st_pt <= durs_sec[indices])*(durs_sec[indices] <= end_pt), True, False)
        fil *= fil_pt
    if args.date_time is not None:
        st_date = datetime.strptime(args.date_time[0], DATE_FMT).timestamp()
        end_date = datetime.strptime(args.date_time[1], DATE_FMT).timestamp()
        fil_dt = np.where((st_date <= pubs_sec[indices])*(pubs_sec[indices] <= end_date), True, False)
        fil *= fil_dt

    for i, idx in enumerate(indices[fil]):
        vid = video_ids[idx]
        title = data[vid]['title']
        url = f'https://www.youtube.com/watch?v={vid}'
        dur = durs[idx]
        time_str = f'{dur[0]:02d}:{dur[1]:02d}:{dur[2]:02d}'
        pub = pubs[idx]
        date_str = pub.strftime('%Y/%m/%d')
        print(f'{i+1}: {title}')
        print(f'\tPlay: {time_str}  Publish: {date_str}')
        print(f'\t{url}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('-s', '--sort', help='specify what to sort',
                        choices=['duration', 'publish', 'none'],
                        default='duration')
    parser.add_argument('--update', help='update the youtube list data.',
                        action='store_true')
    parser.add_argument('-r', '--reverse', help='display in descending order.',
                        action='store_true')
    parser.add_argument('-p', '--playlistId', default=None,
                        help='specify the playlistId to show.')
    parser.add_argument('-pt', '--play-time', help='play time range (min)',
                        nargs=2, type=int)
    parser.add_argument('-dt', '--date-time', help=f'publish time range ("{DATE_FMT.replace("%", "%%")}")',
                        nargs=2, type=str)
    args = parser.parse_args()
    main(args)
