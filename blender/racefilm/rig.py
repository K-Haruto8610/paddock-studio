"""Resolve the approved signs and build a private race rig with Blender 5.3."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from film36.export_props import HERE, read, race_pack, load_asset
from film38.equipment import export
from race_setup import GOING


def colours_for(race):
    """Match recurring G1 races by master ID, never by calendar date alone."""
    review = HERE/'race_review'
    studies = read(review/'g1/approvals.json')['studies']
    master = race['master_id']
    if master in studies:
        row = studies[master]
        if (row['name'], row['venue']) != (race['race'],race['venue']):
            raise ValueError('Sign venue differs from approved colours')
        return {race_pack.KEYS[number]: row['signs'][number]['colours'] for number in ('13','22')}
    entries = HERE.parent/'data/entries'
    ids = [i for i in read(review/'colours.json')
           if read(entries/(i+'.json'))['masterId']==master]
    if len(ids)!=1 or read(entries/(ids[0]+'.json'))['race']['venue']!=race['venue']:
        raise ValueError(('No approved signs',master,race['venue']))
    return race_pack.read_colours(review/'colours.json',ids[0])


def bind(root, job):
    number = job['race_id']
    source = read(root/'inputs/race.json')
    # A revised camera must not pick up later edits to the live declarations.
    card=read(root/'inputs/entries.json')
    if (source['race_id']!=number or card['raceId']!=number or card['masterId']!=source['master_id']
            or sorted([h['number'],h['gate']] for h in card['horses'] if h['status']=='entered')!=source['cards']):
        raise ValueError('Frozen declarations do not match this shoot')
    folder,binding,_ = race_pack.resolve_saved(HERE.parents[1]/'work/AS30-races',source)
    race = binding['race']
    plan = read(root/'work/complete-plan.json')
    conditions = plan['conditions']
    if (race != {k:v for k,v in source.items() if k!='sources'}
            or plan['race']['id']!=number or plan['race']['distance']!=race['metres']
            or conditions!=read(root/'inputs/settings.json')['conditions']
            or conditions['postTime']!=race['post_time']
            or conditions['weather']!=race['weather_code'] or GOING[conditions['going']]!=race['going']
            or conditions['courseDay']!=race['meeting']['courseDay']
            or [[h['number'],h['gate']] for h in plan['race']['horses']]!=race['cards']):
        raise ValueError('The declared field or conditions differ from the saved forecast')
    colours = colours_for(race)
    variants = {}
    if folder is not None and folder.exists():
        race_pack.verify(folder,binding,required=race_pack.KEYS.values())
        if number in read(HERE/'race_review/colours.json'):
            variants = race_pack.colour_versions(folder,binding,HERE/'race_review/colours.json')
            for key,(sub,version) in variants.items():
                race_pack.verify(sub,version,required=[key])
                if version['colours'][key]!=colours[key]:
                    raise ValueError('Wrong sign colours')
    signs = HERE.parents[1]/'work/AS32-signs'/race['master_id']
    approved = read(HERE/'race_review/g1/approvals.json')['studies']
    if signs.exists():
        for key,item in race_pack.catalog.ready(signs,list(colours)).items():
            n, = [num for num,value in race_pack.KEYS.items() if key==value]
            if race_pack.catalog.approval_id(item)!=approved[race['master_id']]['signs'][n]['asset']:
                raise ValueError(('Sign asset changed',n))
    def resolve(n,key):
        if key in colours and signs.exists():
            return load_asset(signs,key),signs.name
        replace_led = n=='16' and 'approved_conditions' in source['sources']
        if key in variants or (folder is not None and folder.exists() and key not in colours and not replace_led):
            sub = variants[key][0] if key in variants else folder
            return load_asset(sub,key),sub.name
        # Prepare only transient instances. This must not create an approval
        # or alter a previously saved version when the field size changes.
        from prepare_race import build
        return build(n,race,colours.get(key)), 'shoot-'+race_pack.catalog.approval_id(race)
    return race,resolve


if __name__ == '__main__':
    root,source = (Path(arg).resolve() for arg in sys.argv[sys.argv.index('--')+1:])
    export(source,root/'props',root/'work',job=read(root/'job.json'))
