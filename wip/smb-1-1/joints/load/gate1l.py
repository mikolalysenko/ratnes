"""gate1l.py BOOK-frames.rltj IMAGE.nes OUTFOLDER first|load|fall: one part of a loading alone at the proved checker (clock/gate1c.py with other false versions). Proves nothing itself. Private."""
import sys
sys.path.insert(0,'$WORK/clock')
import gate1c as g
J=lambda V:'0772=%X 000E=%X'%(V[0x772].bit_length()-1 if V[0x772]&(V[0x772]-1)==0 else 999,V[0xE].bit_length()-1 if V[0xE]&(V[0xE]-1)==0 else 999)
g.SETS.update(first0=dict(changes=[('start-0751',(0,0x751,0)),('start-0752',(0,0x752,1))],images=[('game-9058',0x9058,bytes([0xA9,1]),bytes([0xA9,2]))],name=J),first=dict(changes=[('start-0751',(0,0x751,1)),('start-0772',(0,0x772,1))],images=[('game-9058',0x9058,bytes([0xA9,1]),bytes([0xA9,2])),('game-905D',0x905D,bytes([0xEE,0x72,7]),bytes([0xEA,0xEA,0xEA]))],name=J),
 load=dict(changes=[('start-071E',(0,0x71E,0x0A)),('start-073C',(0,0x73C,1))],images=[('game-86A2',0x86A2,bytes([0xEE,0x3C,7]),bytes([0xEA,0xEA,0xEA]))],name=J),
 fall=dict(changes=[('start-0752',(0,0x752,2)),('start-07F8',(0,0x7F8,5))],images=[('game-B787',0xB786,bytes([0xA9,0x18]),bytes([0xA9,0x17])),('game-8F8B',0x8F8A,bytes([0xA9,9]),bytes([0xA9,8])),('game-914A',0x9148,bytes([0xA0,0]),bytes([0xA0,5]))],name=J))
if __name__=='__main__': g.main(*sys.argv[1:5])
