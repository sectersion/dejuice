/* A minimal X11 client: one decorated window, drawn by hand.
 *
 * The point is the toolchain, not the window: the sandbox image ships gcc,
 * make, pkg-config and the X11 headers plus libX11.so, so C that talks to an
 * X server can be compiled *inside* the container and run inside the nested
 * desktop. Any window manager or desktop you can get onto the display can be
 * the fullscreen app -- this is the proof that the compile step works.
 *
 * Build:  gcc -O2 -o xwin xwin.c -lX11
 * Run:    DISPLAY=:2 ./xwin
 */
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <stdio.h>
#include <stdlib.h>

static Display *dpy;
static Window win;
static GC gc;
static XColor color;

static void setup(void)
{
    Window root = DefaultRootWindow(dpy);
    win = XCreateSimpleWindow(dpy, root, 0, 0, 420, 260, 1,
                               BlackPixel(dpy, DefaultScreen(dpy)),
                               WhitePixel(dpy, DefaultScreen(dpy)));
    XStoreName(dpy, win, "Compiled in the sandbox");
    XSetIconName(dpy, win, "xwin");

    XClassHint hint;
    char cls[] = "xwin", inst[] = "xwin";
    hint.res_name = inst;
    hint.res_class = cls;
    XSetClassHint(dpy, win, &hint);

    /* Ask the window manager for a normal window, not a kiosk override. */
    XWMHints wmh;
    wmh.flags = InputHint | StateHint;
    wmh.input = True;
    wmh.initial_state = NormalState;
    XSetWMHints(dpy, win, &wmh);

    XSelectInput(dpy, win, ExposureMask | ButtonPressMask | KeyPressMask);
    gc = XCreateGC(dpy, win, 0, NULL);
    XMapWindow(dpy, win);
}

static void draw(XColor c)
{
    XSetForeground(dpy, gc, c.pixel);
    XClearWindow(dpy, win);
    XFillRectangle(dpy, win, gc, 20, 20, 380, 140);
    XSetForeground(dpy, gc, BlackPixel(dpy, DefaultScreen(dpy)));
    XDrawRectangle(dpy, win, gc, 20, 20, 380, 140);
    XFlush(dpy);
}

int main(void)
{
    dpy = XOpenDisplay(NULL);
    if (!dpy) {
        fprintf(stderr, "xwin: cannot open display %s\n",
                getenv("DISPLAY") ? getenv("DISPLAY") : "(unset)");
        return 1;
    }
    setup();

    color.flags = DoRed | DoGreen | DoBlue;
    color.red = 60; color.green = 110; color.blue = 190;
    XAllocColor(dpy, DefaultColormap(dpy, DefaultScreen(dpy)), &color);
    draw(color);

    XEvent ev;
    for (;;) {
        XNextEvent(dpy, &ev);
        if (ev.type == Expose) {
            draw(color);
        } else if (ev.type == ButtonPress) {
            color.red = (color.red + 57) % 256;
            color.green = (color.green + 29) % 256;
            color.blue = (color.blue + 91) % 256;
            XAllocColor(dpy, DefaultColormap(dpy, DefaultScreen(dpy)), &color);
            draw(color);
        } else if (ev.type == KeyPress) {
            break;
        }
    }
    XCloseDisplay(dpy);
    return 0;
}
