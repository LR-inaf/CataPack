"""Check file:// rendering/search with network DNS blocked in a fresh Chromium profile.

No user browser profile or system network settings are modified. Requires a local
Chrome/Chromium/Edge executable; pass --browser on unsupported locations.
"""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile
from catapack.documentation import documentation_path


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--browser')
    args=parser.parse_args()
    browser=args.browser or next((str(p) for p in (
        Path('C:/Program Files/Google/Chrome/Application/chrome.exe'),
        Path('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')) if p.is_file()),None)
    browser=browser or shutil.which('google-chrome') or shutil.which('chromium')
    if not browser:raise SystemExit('Provide --browser with a Chromium/Chrome/Edge executable.')
    root=Path(__file__).resolve().parents[1]
    output=root/'.tmp/manual-browser';output.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='profile-',dir=output) as profile:
        base=[browser,'--headless=new','--disable-gpu','--no-first-run','--no-default-browser-check',
              '--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND',
              '--user-data-dir='+profile,'--window-size=1440,1000','--virtual-time-budget=5000']
        for page in ('index','methods','getting-started','search'):
            url=(documentation_path().parent/(page+'.html')).as_uri()
            if page=='search':url+='?q=ransac'
            result=subprocess.run([*base,'--dump-dom','--screenshot='+str(output/(page+'.png')),url],
                capture_output=True,timeout=60)
            dom=result.stdout.decode('utf-8',errors='replace')
            (output/(page+'.html')).write_text(dom,encoding='utf-8')
            if result.returncode or '<body' not in dom:
                raise RuntimeError(result.stderr.decode(errors='replace')[-1200:])
            if page=='search':
                from bs4 import BeautifulSoup
                results=BeautifulSoup(dom,'html.parser').select_one('#search-results')
                if not results or not results.select('li a'):
                    raise RuntimeError('Offline search produced no results: '+str(results))
                print('Offline search results:',len(results.select('li a')))
            else:
                assert 'CataPack' in dom
            print('Rendered locally:',page)
    print('Browser evidence:',output)


if __name__=='__main__':main()
