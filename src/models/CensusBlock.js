const { DataTypes } = require('sequelize');

module.exports = (sequelize) => {
  const CensusBlock = sequelize.define('CensusBlock', {
    gid: {
      type: DataTypes.INTEGER,
      primaryKey: true,
      autoIncrement: true
    },
    blkid: {
      type: DataTypes.STRING(15),
      allowNull: true
    },
    popn_total: {
      type: DataTypes.DOUBLE,
      allowNull: true
    },
    boroname: {
      type: DataTypes.STRING(50),
      allowNull: true
    },
    geom: {
      type: DataTypes.GEOMETRY('MULTIPOLYGON', 26918),
      allowNull: true
    }
  }, {
    tableName: 'nyc_census_blocks',
    timestamps: false
  });

  return CensusBlock;
};
