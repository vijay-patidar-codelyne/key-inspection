"""Synthetic test images, not actual lock-set references."""
import cv2, numpy as np, base64

def sample(kind='key',bad=False,number='76421',variant=0):
    a=np.full((420,850,3),22,np.uint8)
    if kind=='lock':
        cv2.rectangle(a,(250,95),(600,325),(200,200,200),-1);cv2.putText(a,number,(300,230),cv2.FONT_HERSHEY_SIMPLEX,1.7,(20,20,20),3,cv2.LINE_AA)
    else:
        cv2.ellipse(a,(206,210),(125,104),0,0,360,(205,205,205),-1)
        cv2.rectangle(a,(260,168),(755,251),(205,205,205),-1)
        # Abstract irregular test silhouette; no real-world key specification.
        cv2.rectangle(a,(470,230),(520,255),(22,22,22),-1)
        cv2.rectangle(a,(630,182 if bad else 237),(705 if bad else 683,255),(22,22,22),-1)
        cv2.putText(a,number,(107,224),cv2.FONT_HERSHEY_SIMPLEX,1.03,(20,20,20),2,cv2.LINE_AA)
    if variant: a[5,5]=variant+22
    return a

def data(a): return 'data:image/png;base64,'+base64.b64encode(cv2.imencode('.png',a)[1]).decode()


def closeup(number):
    a=np.full((300,850,3),240,np.uint8)
    cv2.putText(a,number,(110,210),cv2.FONT_HERSHEY_SIMPLEX,4,(15,15,15),8,cv2.LINE_AA)
    return a
