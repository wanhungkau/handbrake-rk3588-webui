#!/usr/bin/env python3
"""
Surgical RKMPP bugfix patcher for emcd39/handbrake-rk3588 (commit 76929b94a).

Fixes 3 verified root-cause bugs found on RK3588 (Rockchip RK3588, Linux 6.1):
1. libhb/encavcodec.c:
   - Fix `rc_mode` value `"cqp"` -> `"CQP"` so `-q` (Constant Quality) works
     with ffmpeg-rockchip 8.1 (`libavcodec/rkmppenc.h` defines uppercase "CQP").
2. libhb/common.c:
   - In `pix_fmt_is_supported()`, restrict `AV_PIX_FMT_DRM_PRIME` pipeline to
     8-bit (`NV12`). RK3588 MPP 10-bit decoder outputs `NV15` (RGA2 input only),
     while HandBrake previously chose `P010LE` (RGA3 only), causing `scale_rkrga`
     to fail with `RGA blit failed: -12` and inserting a redundant Format pass.
     Selecting `NV12` lets RGA2 convert `NV15 -> NV12` natively in one zero-copy pass.
3. libhb/decavcodec.c:
   - Set `pv->context->extra_hw_frames = 30` for `AV_HWDEVICE_TYPE_RKMPP` so
     rkmppdec's DRM buffer pool does not starve under HandBrake's FIFO queues.
   - Handle `AVERROR(EAGAIN)` from `avcodec_send_packet()` by draining
     `avcodec_receive_frame()` and retrying instead of dropping packets.
"""
import os
import sys


def patch_file(root, rel_path, replacements):
    path = os.path.join(root, rel_path)
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()

    newline = "\r\n" if "\r\n" in text else "\n"
    norm = text.replace("\r\n", "\n")

    for desc, target, replacement in replacements:
        if replacement in norm:
            print(f"[SKIP] {rel_path}: {desc} (already applied)")
            continue
        count = norm.count(target)
        if count != 1:
            raise RuntimeError(
                f"Patch failed for {rel_path} ({desc}): expected 1 occurrence, found {count}"
            )
        norm = norm.replace(target, replacement, 1)
        print(f"[OK]   {rel_path}: {desc}")

    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(norm.replace("\n", newline))


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else "."

    # Fix 1: libhb/encavcodec.c — uppercase "CQP" for ffmpeg-rockchip 8.1
    patch_file(root, "libhb/encavcodec.c", [
        (
            "Fix RKMPP rc_mode 'cqp' -> 'CQP'",
            '            av_dict_set(&av_opts, "rc_mode", "cqp", 0);\n'
            '            av_dict_set(&av_opts, "qp_init", quality, 0);',
            '            av_dict_set(&av_opts, "rc_mode", "CQP", 0);\n'
            '            av_dict_set(&av_opts, "qp_init", quality, 0);',
        ),
    ])

    # Fix 2: libhb/common.c — keep RKMPP DRM_PRIME pipeline in 8-bit NV12
    patch_file(root, "libhb/common.c", [
        (
            "Avoid 10-bit P010LE in RKMPP DRM_PRIME pipeline (use RGA2 NV15->NV12 directly)",
            '    if (pix_fmt_bit_depth > title_bit_depth)\n'
            '    {\n'
            '        return 0;\n'
            '    }',
            '    if (pix_fmt_bit_depth > title_bit_depth)\n'
            '    {\n'
            '        return 0;\n'
            '    }\n'
            '\n'
            '    // RK3588 MPP encoder expects 8-bit NV12 and RGA2 converts 10-bit NV15 -> NV12\n'
            '    // natively, whereas NV15 -> P010LE crosses RGA2/RGA3 and fails with -12.\n'
            '    if (job->hw_pix_fmt == AV_PIX_FMT_DRM_PRIME && pix_fmt_bit_depth > 8)\n'
            '    {\n'
            '        return 0;\n'
            '    }',
        ),
    ])

    # Fix 3: libhb/decavcodec.c — extra_hw_frames for RKMPP + EAGAIN retry loop
    patch_file(root, "libhb/decavcodec.c", [
        (
            "Set extra_hw_frames = 30 for RKMPP decoder pool",
            '#if HB_PROJECT_FEATURE_MF\n'
            '        if (w->hw_accel && w->hw_accel->type == AV_HWDEVICE_TYPE_D3D11VA)\n'
            '        {\n'
            '           pv->context->extra_hw_frames = 30;\n'
            '        }\n'
            '#endif',
            '#if HB_PROJECT_FEATURE_MF\n'
            '        if (w->hw_accel && w->hw_accel->type == AV_HWDEVICE_TYPE_D3D11VA)\n'
            '        {\n'
            '           pv->context->extra_hw_frames = 30;\n'
            '        }\n'
            '#endif\n'
            '        if (w->hw_accel && w->hw_accel->type == AV_HWDEVICE_TYPE_RKMPP)\n'
            '        {\n'
            '            pv->context->extra_hw_frames = 30;\n'
            '        }',
        ),
        (
            "Handle AVERROR(EAGAIN) from avcodec_send_packet without dropping packets",
            '    ret = avcodec_send_packet(pv->context, avp);\n'
            '    av_packet_unref(avp);\n'
            '    if (ret < 0 && ret != AVERROR_EOF)\n'
            '    {\n'
            '        ++pv->decode_errors;\n'
            '        return 0;\n'
            '    }\n'
            '\n'
            '    do\n'
            '    {\n'
            '        ret = avcodec_receive_frame(pv->context, recv_frame);\n'
            '        if (ret < 0 && ret != AVERROR(EAGAIN) && ret != AVERROR_EOF)\n'
            '        {\n'
            '            ++pv->decode_errors;\n'
            '        }\n'
            '        if (ret < 0)\n'
            '        {\n'
            '            break;\n'
            '        }\n'
            '        got_picture = 1;',
            '    int send_ret = avcodec_send_packet(pv->context, avp);\n'
            '    int send_retries = 0;\n'
            '    if (send_ret < 0 && send_ret != AVERROR_EOF && send_ret != AVERROR(EAGAIN))\n'
            '    {\n'
            '        av_packet_unref(avp);\n'
            '        ++pv->decode_errors;\n'
            '        return 0;\n'
            '    }\n'
            '\n'
            '    do\n'
            '    {\n'
            '        ret = avcodec_receive_frame(pv->context, recv_frame);\n'
            '        if (ret < 0 && ret != AVERROR(EAGAIN) && ret != AVERROR_EOF)\n'
            '        {\n'
            '            ++pv->decode_errors;\n'
            '        }\n'
            '        if (ret < 0)\n'
            '        {\n'
            '            if (send_ret == AVERROR(EAGAIN) && send_retries < 400)\n'
            '            {\n'
            '                send_retries++;\n'
            '                if (ret == AVERROR(EAGAIN))\n'
            '                {\n'
            '                    hb_snooze(5);\n'
            '                }\n'
            '                send_ret = avcodec_send_packet(pv->context, avp);\n'
            '                if (send_ret == 0 || send_ret == AVERROR_EOF || send_ret == AVERROR(EAGAIN))\n'
            '                {\n'
            '                    ret = 0;\n'
            '                    continue;\n'
            '                }\n'
            '                ++pv->decode_errors;\n'
            '            }\n'
            '            break;\n'
            '        }\n'
            '        got_picture = 1;',
        ),
        (
            "Retry pending send_packet after draining a frame and unref packet after loop",
            '        // recompute the frame/field duration, because sometimes it changes\n'
            '        compute_frame_duration( pv );\n'
            '        filter_video(pv);\n'
            '    } while (ret >= 0);',
            '        // recompute the frame/field duration, because sometimes it changes\n'
            '        compute_frame_duration( pv );\n'
            '        filter_video(pv);\n'
            '        if (send_ret == AVERROR(EAGAIN))\n'
            '        {\n'
            '            send_ret = avcodec_send_packet(pv->context, avp);\n'
            '        }\n'
            '    } while (ret >= 0 || send_ret == AVERROR(EAGAIN));\n'
            '    av_packet_unref(avp);',
        ),
    ])

    print("\nAll RKMPP patches applied successfully!")


if __name__ == "__main__":
    main()
