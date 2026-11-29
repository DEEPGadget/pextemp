/* mpicfg: read-only MPI config page access through /dev/mpt3ctl (mpt3sas).
 *   mpicfg scan IOC                         list every page header that answers
 *   mpicfg read IOC TYPE NUM [EXT [ADDR]]   hex-dump one page (TYPE 0x0f + EXT for extended pages)
 * Only PAGE_HEADER and READ_CURRENT actions are ever sent.
 */
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

struct mpt3_ioctl_header { uint32_t ioc_number, port_number, max_data_size; };
struct mpt3_ioctl_command {
	struct mpt3_ioctl_header hdr;
	uint32_t timeout;
	void *reply_frame_buf_ptr, *data_in_buf_ptr, *data_out_buf_ptr, *sense_data_ptr;
	uint32_t max_reply_bytes, data_in_size, data_out_size, max_sense_bytes, data_sge_offset;
	uint8_t mf[1];
};
#define MPT3COMMAND _IOWR('L', 20, struct mpt3_ioctl_command)

static int fd;

struct hdr { uint8_t ver, len, num, type; uint16_t extlen; uint8_t exttype; };

static int cfg(int ioc, uint8_t act, struct hdr *h, uint32_t addr, uint8_t *page, uint32_t pagesz, uint32_t *loginfo)
{
	size_t sz = sizeof(struct mpt3_ioctl_command) + 512;
	struct mpt3_ioctl_command *c = calloc(1, sz);
	uint8_t reply[128] = {0};
	c->hdr.ioc_number = ioc;
	c->hdr.max_data_size = sz;
	c->timeout = 10;
	c->reply_frame_buf_ptr = reply;
	c->max_reply_bytes = sizeof(reply);
	c->data_in_buf_ptr = page;
	c->data_in_size = page ? pagesz : 0;
	c->data_sge_offset = 0x1C / 4;
	uint8_t *mf = c->mf;
	mf[0x00] = act;
	mf[0x03] = 0x04; /* CONFIG */
	mf[0x04] = h->extlen & 0xff; mf[0x05] = h->extlen >> 8; mf[0x06] = h->exttype;
	mf[0x14] = h->ver; mf[0x15] = h->len; mf[0x16] = h->num; mf[0x17] = h->type;
	memcpy(mf + 0x18, &addr, 4);
	int r = ioctl(fd, MPT3COMMAND, c);
	free(c);
	if (r < 0) return -errno;
	if (loginfo) memcpy(loginfo, reply + 0x10, 4);
	uint16_t st = (reply[0x0E] | reply[0x0F] << 8) & 0x7FFF;
	if (act == 0 && !st) {
		h->ver = reply[0x14]; h->len = reply[0x15]; h->num = reply[0x16]; h->type = reply[0x17];
		h->extlen = reply[0x04] | reply[0x05] << 8; h->exttype = reply[0x06];
	}
	return st;
}

static uint32_t plen(struct hdr *h) { return (h->type & 0x0f) == 0x0f ? h->extlen * 4u : h->len * 4u; }

static void dump(const uint8_t *b, uint32_t n)
{
	for (uint32_t i = 0; i < n; i += 16) {
		printf("    %04x:", i);
		for (uint32_t j = i; j < i + 16 && j < n; j++) printf(" %02x", b[j]);
		printf("\n");
	}
}

int main(int argc, char **argv)
{
	if (argc < 3) { fprintf(stderr, "usage: mpicfg scan IOC | read IOC TYPE NUM [EXT [ADDR]]\n"); return 2; }
	fd = open("/dev/mpt3ctl", O_RDWR);
	if (fd < 0) { perror("/dev/mpt3ctl"); return 1; }
	int ioc = strtol(argv[2], 0, 0);
	if (!strcmp(argv[1], "scan")) {
		static const uint8_t types[] = {0x00, 0x01, 0x02, 0x03, 0x04, 0x09};
		for (unsigned t = 0; t < sizeof types; t++)
			for (int n = 0; n < 16; n++) {
				struct hdr h = {.num = n, .type = types[t]};
				int st = cfg(ioc, 0, &h, 0, 0, 0, 0);
				if (!st) printf("type 0x%02x page %2d: ver %u len %u bytes\n", types[t], n, h.ver, plen(&h));
			}
		for (int e = 0x10; e <= 0x3f; e++)
			for (int n = 0; n < 16; n++) {
				struct hdr h = {.num = n, .type = 0x0f, .exttype = e};
				int st = cfg(ioc, 0, &h, 0, 0, 0, 0);
				if (!st) printf("ext 0x%02x page %2d: ver %u len %u bytes\n", e, n, h.ver, plen(&h));
			}
		return 0;
	}
	if (!strcmp(argv[1], "read") && argc >= 5) {
		struct hdr h = {.type = strtol(argv[3], 0, 0), .num = strtol(argv[4], 0, 0)};
		if (argc > 5) h.exttype = strtol(argv[5], 0, 0);
		uint32_t addr = argc > 6 ? strtoul(argv[6], 0, 0) : 0, li = 0;
		int st = cfg(ioc, 0, &h, addr, 0, 0, &li);
		if (st) { printf("header status 0x%x loginfo 0x%08x\n", st, li); return 1; }
		uint32_t n = plen(&h);
		if (!n || n > 4096) { printf("bad length %u\n", n); return 1; }
		uint8_t *b = calloc(1, n);
		st = cfg(ioc, 1, &h, addr, b, n, &li);
		printf("ioc%d type 0x%02x ext 0x%02x page %u addr 0x%x: status 0x%x len %u\n", ioc, h.type, h.exttype, h.num, addr, st, n);
		if (!st) dump(b, n);
		return st != 0;
	}
	return 2;
}
