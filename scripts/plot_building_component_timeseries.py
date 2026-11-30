#!/usr/bin/env python3
"""Plot archived building-mean LOS components without refitting or rebasing."""
import argparse
import json
from pathlib import Path
import pandas as pd
import matplotlib.pyplot as plt


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--results',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--dpi',type=int,default=150)
    args=parser.parse_args()
    model=json.loads((args.results/'model_summary.json').read_text())
    tables=[(track,args.results/('mean_timeseries_'+track+'.csv')) for track in ['ASC','DESC']]
    tables=[(track,p) for track,p in tables if p.is_file()]
    if not tables:raise ValueError('No archived mean_timeseries_ASC/DESC.csv')
    fig,axes=plt.subplots(len(tables),1,figsize=(10,4*len(tables)),squeeze=False,constrained_layout=True)
    for ax,(track,p) in zip(axes[:,0],tables):
        frame=pd.read_csv(p);dates=pd.to_datetime(frame['date'])
        fields=[('observed_mm','Total Displacement'),('uniform_mm','Uniform Settlement'),('height_mm','Height-Dependent Component')]
        if model.get('joint') is True:fields.append(('ew_mm','E-W Tilt'))
        fields.append(('residual_mm','Residual LOS'))
        for field,name in fields:
            if field in frame:ax.plot(dates,frame[field],label=name)
        ax.set(title=track+' · archived fitted-population means',ylabel='LOS displacement (mm)',xlabel='Native acquisition date');ax.legend()
    fig.suptitle('Source fitted reference retained; residual LOS is not independently measured differential settlement')
    args.out.parent.mkdir(parents=True,exist_ok=True);fig.savefig(args.out,dpi=args.dpi);plt.close(fig)

if __name__=='__main__':main()
