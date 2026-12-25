"""falsify.py ROM.nes OUT.nes a|b: a deliberately wrong version of the game, to see that the checker refuses the book p89 where it must. Says nothing about the game.
 a  the head test no longer looks at the block timer 0784 (it reads 0704 instead): refused at DCDF
 b  the size change needs eleven counts instead of ten: refused at F0BA"""
import sys
d=bytearray(open(sys.argv[1],'rb').read());a,v={'a':(0xDCE0,0x04),'b':(0xF0BB,0x0B)}[sys.argv[3]]
assert d[:4]==b'NES\x1a' and len(d)==0x10+0x8000+0x2000,'an image with 32 KB of program and 8 KB of pictures is expected'
d[a-0x8000+0x10]=v;open(sys.argv[2],'wb').write(d);print('written: %04X = %02X'%(a,v))
