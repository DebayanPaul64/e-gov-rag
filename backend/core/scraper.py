import os
import requests
import urllib3
import asyncio
from urllib.parse import urljoin
from playwright.async_api import async_playwright

# Suppress SSL warnings
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

async def download_pdf_async(full_url, file_path, headers):
    max_retries = 3
    for attempt in range(max_retries):
        try:
            pdf_response = await asyncio.to_thread(
                requests.get, full_url, headers=headers, timeout=20, verify=False
            )
            pdf_response.raise_for_status()

            with open(file_path, 'wb') as pdf_file:
                pdf_file.write(pdf_response.content)
            
            print(f"        [+] SUCCESS: {os.path.basename(file_path)}")
            return True

        except Exception:
            if attempt < max_retries - 1:
                await asyncio.sleep(2)
            else:
                print(f"        [X] FAILED (Server Down): {os.path.basename(file_path)}")
                return False
    return False

async def run_crawler(portal_url):
    save_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data')
    if not os.path.exists(save_dir):
        os.makedirs(save_dir)

    print(f"[*] Firing up Playwright Crawler on: {portal_url}")
    print("[*] SPEED MODE ACTIVATED: Using Smart Waits and Concurrent Downloads.\n")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()

        try:
            print("================ PHASE 1: COLLECTING ALL SCHEMES ================")
            await page.goto(portal_url, wait_until="domcontentloaded", timeout=60000)
            await page.wait_for_timeout(3000)

            all_scheme_links = set()
            page_number = 1

            while True:
                print(f"[*] Scanning Page {page_number}...")
                
                # Extract links
                current_page_links = await page.evaluate("""() => {
                    const links = Array.from(document.querySelectorAll('a[href]'));
                    return links.map(a => a.href).filter(href => href.includes('/schemes/'));
                }""")
                
                new_links = set(current_page_links)
                
                # Safety check: If we didn't find any NEW links, we are stuck in a loop. Stop here.
                if new_links.issubset(all_scheme_links):
                    print("[*] No new schemes found on this page. Pagination complete!")
                    break

                all_scheme_links.update(new_links)
                print(f"    -> Gathered {len(new_links)} links (Total: {len(all_scheme_links)})")

                # --- UPGRADED BULLETPROOF PAGINATION ---
                # 1. Scroll to the bottom to trigger lazy-rendered pagination
                await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                await page.wait_for_timeout(1000)

                clicked_next = False
                
                # 2. Try an arsenal of generic "Next" buttons
                next_selectors = [
                    'button:has-text("Next")', 'button:has-text("NEXT")',
                    'a:has-text("Next")', 'a:has-text("NEXT")',
                    '[aria-label*="next" i]', '[title*="next" i]',
                    'button:has-text("Load More")', 'a:has-text("Load More")',
                    '.next', '.pagination-next', 'svg[data-testid="NavigateNextIcon"]'
                ]
                
                for selector in next_selectors:
                    try:
                        btn = page.locator(selector).first
                        if await btn.is_visible(timeout=500):
                            if await btn.is_disabled():
                                print("    -> 'Next' button is disabled. Reached the end!")
                                clicked_next = False
                                break
                            await btn.scroll_into_view_if_needed()
                            await btn.click()
                            clicked_next = True
                            print(f"    -> Clicked generic 'Next' button.")
                            break
                    except Exception:
                        continue
                
                # 3. If standard 'Next' isn't found, actively hunt for the specific next page number!
                if not clicked_next:
                    next_num = page_number + 1
                    number_selectors = [
                        f'button:text-is("{next_num}")', f'a:text-is("{next_num}")', 
                        f'li:text-is("{next_num}")', f'[aria-label="Page {next_num}"]',
                        f'[aria-label="Go to page {next_num}"]'
                    ]
                    for selector in number_selectors:
                        try:
                            btn = page.locator(selector).first
                            if await btn.is_visible(timeout=500):
                                await btn.scroll_into_view_if_needed()
                                await btn.click()
                                clicked_next = True
                                print(f"    -> Clicked exact page number: {next_num}")
                                break
                        except Exception:
                            continue

                if clicked_next:
                    # Wait for React to fetch and draw the new list of schemes
                    await page.wait_for_timeout(3000) 
                    page_number += 1
                else:
                    print("[*] Could not find any more pagination buttons. Moving to Phase 2.")
                    break

            if not all_scheme_links:
                print("[!] No scheme links found. Exiting.")
                return

            all_scheme_links = list(all_scheme_links)
            print(f"\n[*] FAST PHASE 1 COMPLETE: {len(all_scheme_links)} unique schemes found!\n")


            print("================ PHASE 2: CONCURRENT PDF DOWNLOADING ================")
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0',
                'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
                'Connection': 'keep-alive'
            }
            total_pdfs_downloaded = 0

            for idx, scheme_url in enumerate(all_scheme_links, 1):
                print(f"\n--- [{idx}/{len(all_scheme_links)}] Inspecting: {scheme_url} ---")

                try:
                    await page.goto(scheme_url, wait_until="domcontentloaded", timeout=30000)
                    await page.wait_for_timeout(2000)

                    pdf_links = await page.evaluate("""() => {
                        const links = Array.from(document.querySelectorAll('a[href]'));
                        return links.map(a => a.href).filter(href => href.toLowerCase().includes('.pdf'));
                    }""")

                    pdf_links = list(set(pdf_links))

                    if not pdf_links:
                        print("    [!] No PDFs found.")
                        continue

                    print(f"    [*] Found {len(pdf_links)} PDF(s). Downloading CONCURRENTLY...")
                    
                    download_tasks = []
                    for full_url in pdf_links:
                        file_name = full_url.split('/')[-1].split('?')[0]
                        if not file_name.endswith('.pdf'): file_name += '.pdf'

                        file_path = os.path.join(save_dir, file_name)
                        counter = 1
                        while os.path.exists(file_path):
                            name_part = file_name.replace('.pdf', '')
                            file_path = os.path.join(save_dir, f"{name_part}_{counter}.pdf")
                            counter += 1

                        download_tasks.append(download_pdf_async(full_url, file_path, headers))

                    results = await asyncio.gather(*download_tasks)
                    total_pdfs_downloaded += sum(results)

                except Exception:
                    print(f"    [!] Failed to load scheme page (Skipping)")

            print(f"\n================ CRAWL COMPLETE ================")
            print(f"[*] Lightning Fast Crawl Finished! Successfully saved {total_pdfs_downloaded} PDFs.")

        except Exception as e:
            print(f"[!] Critical Playwright error: {e}")
        finally:
            await browser.close()

if __name__ == "__main__":
    PORTAL_URL = "https://www.myscheme.gov.in/search"
    asyncio.run(run_crawler(PORTAL_URL))