import os
import scrapy
from scrapy.linkextractors import LinkExtractor
from w3lib.html import remove_tags


class DataMatrixSpider(scrapy.Spider):
    name = "datamatrix"
    allowed_domains = [d for d in os.environ.get("ALLOW_DOMAINS", "").split(",") if d]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._lx = LinkExtractor(allow_domains=self.allowed_domains)
        self._maxdepth = int(os.environ.get("DM_DEPTH", "1"))

    async def start(self):
        for url in [u for u in os.environ.get("START_URLS", "").split(",") if u]:
            yield scrapy.Request(url, callback=self.parse_page, meta={"depth": 0}, dont_filter=True)

    def parse_page(self, response):
        title = response.css("title::text").get(default="").strip()
        text = " ".join(remove_tags(response.text).split())[:6000]
        yield {"url": response.url, "title": title, "text": text}
        depth = response.meta.get("depth", 0)
        if depth < self._maxdepth:
            for link in self._lx.extract_links(response):
                yield response.follow(link, callback=self.parse_page, meta={"depth": depth + 1})
